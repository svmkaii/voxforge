"""PortAudio/WASAPI streams. Inference never runs in a device callback.

Python callbacks are bounded and reuse capture buffers; this is soft realtime,
not a claim of allocation-free, native hard realtime.
"""

import math
import queue
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass

import numpy as np

from .config import Profile
from .engine import WOkadaEngine
from .dynamics import SpeechDynamics
from .storage import Store


@contextmanager
def windows_audio_thread():
    """WASAPI needs COM on each thread that opens/starts/closes a stream."""
    if sys.platform != "win32":
        yield
        return
    import ctypes

    ole32 = ctypes.WinDLL("ole32")
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoUninitialize.argtypes = []
    ole32.CoUninitialize.restype = None
    result = ole32.CoInitializeEx(None, 0)  # COINIT_MULTITHREADED
    # An existing STA belongs to its caller: do not change or uninitialize it.
    if result < 0 and result != -2147417850:  # RPC_E_CHANGED_MODE
        raise RuntimeError(f"Initialisation audio Windows impossible (COM 0x{result & 0xffffffff:08X}).")
    try:
        yield
    finally:
        if result >= 0:
            ole32.CoUninitialize()


def sounddevice():
    try:
        import sounddevice as sd

        return sd
    except (ImportError, OSError) as exc:
        raise RuntimeError("PortAudio indisponible : installez les dépendances audio.") from exc


def devices() -> list[dict]:
    sd = sounddevice()
    hosts = sd.query_hostapis()
    result = []
    for index, device in enumerate(sd.query_devices()):
        host = hosts[device["hostapi"]]["name"]
        name = device["name"]
        result.append(
            {
                "id": index,
                "name": name,
                "host": host,
                "input_channels": device["max_input_channels"],
                "output_channels": device["max_output_channels"],
                "sample_rate": device["default_samplerate"],
                "virtual_cable": "vb-audio" in name.lower() or "cable input" in name.lower()
                or "cable output" in name.lower(),
                "identity": f"{host}:{name}",
            }
        )
    return result


def dbfs(samples: np.ndarray) -> float:
    rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
    return max(-120, 20 * math.log10(max(rms, 1e-6)))


def preprocess(samples: np.ndarray, profile: Profile, apply_gate: bool = True) -> tuple[np.ndarray, dict]:
    clean = np.nan_to_num(samples, nan=0, posinf=0, neginf=0).astype(np.float32)
    clean *= 10 ** (profile.input_gain_db / 20)
    input_db = dbfs(clean)
    clipped = int(np.count_nonzero(np.abs(clean) > 1))
    if profile.mute or (apply_gate and input_db < profile.gate_db):
        clean.fill(0)
    np.clip(clean, -1, 1, out=clean)
    return clean, {"input_db": input_db, "clipped_samples": clipped}


def limit_output(samples: np.ndarray, gain_db: float) -> tuple[np.ndarray, int]:
    output = np.nan_to_num(samples).astype(np.float32)
    output *= 10 ** (gain_db / 20)
    clipped = int(np.count_nonzero(np.abs(output) > 0.98))
    # Smooth knee avoids the flat-topped peaks of hard clipping. Quiet samples
    # remain unchanged and this adds no lookahead latency.
    peaks = np.abs(output) > 0.9
    output[peaks] = np.sign(output[peaks]) * (0.9 + 0.08 * np.tanh((np.abs(output[peaks]) - 0.9) / 0.08))
    return output, clipped


@dataclass
class Packet:
    samples: np.ndarray
    captured_at: float
    generation: int = 0


class Playback:
    """Bounded block FIFO; partially consumed blocks survive callback-size changes."""

    def __init__(self, blocks: int, prefill: int = 1):
        self.queue: queue.Queue[Packet] = queue.Queue(maxsize=blocks)
        self.current: Packet | None = None
        self.offset = 0
        self.underruns = 0
        self.dropped = 0
        self.last_age_ms: float | None = None
        self.signal_db = -120.0
        self.prefill = min(blocks, prefill)
        self.priming = True
        self.has_played = False
        self.active_generation: int | None = None

    def put(self, packet: Packet):
        try:
            self.queue.put_nowait(packet)
        except queue.Full:
            try:
                self.queue.get_nowait()
            except queue.Empty:
                pass
            self.dropped += 1
            try:
                self.queue.put_nowait(packet)
            except queue.Full:
                self.dropped += 1

    def render(self, outdata: np.ndarray, now: float, silence: bool = False, generation: int | None = None):
        outdata.fill(0)
        if generation != self.active_generation:
            self.active_generation = generation
            self.priming = True
        if self.priming:
            # Wait for a small reserve at startup and after a starvation. Starting
            # at the first completed inference exposes every scheduling variation.
            if self.queue.qsize() < self.prefill:
                return
            self.priming = False
        position = 0
        while position < len(outdata):
            if self.current is None:
                try:
                    self.current = self.queue.get_nowait()
                    self.offset = 0
                except queue.Empty:
                    if self.has_played:
                        self.underruns += 1
                    self.priming = True
                    break
            if generation is not None and self.current.generation != generation:
                self.current = None
                self.dropped += 1
                continue
            count = min(len(outdata) - position, len(self.current.samples) - self.offset)
            if not silence:
                outdata[position : position + count] = self.current.samples[
                    self.offset : self.offset + count, None
                ]
            self.last_age_ms = max(0, (now - self.current.captured_at) * 1000)
            self.offset += count
            position += count
            self.has_played = True
            if self.offset >= len(self.current.samples):
                self.current = None


class AudioSession:
    def __init__(self, profile: Profile, store: Store):
        self.profile = profile.model_copy(deep=True)
        self.store = store
        self.stop_event = threading.Event()
        self.captures: queue.Queue = queue.Queue(maxsize=profile.queue_blocks)
        self.pool: queue.Queue = queue.Queue()
        for _ in range(profile.queue_blocks + 3):
            self.pool.put(np.empty(profile.block_frames, dtype=np.float32))
        self.capture_buffer: np.ndarray | None = None
        self.capture_offset = 0
        self.capture_started = 0.0
        self.dynamics = SpeechDynamics(profile.sample_rate)
        prefill = profile.playback_buffer_blocks if profile.conversion else 1
        self.playback = Playback(profile.queue_blocks, prefill=prefill)
        self.monitor = Playback(profile.queue_blocks, prefill=prefill)
        self.engine: WOkadaEngine | None = None
        self.streams: list = []
        self.worker: threading.Thread | None = None
        self.started_at = None
        self.metrics = {
            "input_db": -120,
            "output_db": -120,
            "input_overflows": 0,
            "capture_dropped": 0,
            "output_status_incidents": 0,
            "monitor_status_incidents": 0,
            "clipped_samples": 0,
            "processed_blocks": 0,
            "engine_roundtrip_ms": None,
            "engine_main_ms": None,
            "preprocess_ms": None,
            "capture_reported_ms": None,
            "playback_reported_ms": None,
            "total_loopback_ms": None,
            "error": None,
            "backend": "Voix naturelle",
            "waveform": [],
        }
        self.ready = False
        self.generation = 0

    @windows_audio_thread()
    def start(self):
        available = {item["id"]: item for item in devices()}
        for kind, device_id, identity in [
            ("input", self.profile.input_device, self.profile.input_identity),
            ("output", self.profile.output_device, self.profile.output_identity),
            ("monitor", self.profile.monitor_device, self.profile.monitor_identity),
        ]:
            if kind == "monitor" and not self.profile.monitoring:
                continue
            if device_id is None or device_id not in available:
                raise ValueError(f"Périphérique {kind} absent : actualisez la liste et sélectionnez-le.")
            device = available[device_id]
            channel_key = "input_channels" if kind == "input" else "output_channels"
            if not device[channel_key]:
                raise ValueError(f"Le périphérique {kind} n'a pas le bon sens audio.")
            if identity and identity != device["identity"]:
                raise ValueError("Les identifiants audio ont changé ; resélectionnez les périphériques.")
            if kind == "input" and device["virtual_cable"]:
                raise ValueError("Sélectionnez un microphone physique, pas le retour VB-CABLE.")
            if kind == "monitor" and device["virtual_cable"]:
                raise ValueError("Le monitoring doit aller vers un casque, pas un câble virtuel.")
        sd = sounddevice()
        for kind, device_id in [
            ("input", self.profile.input_device),
            ("output", self.profile.output_device),
            ("monitor", self.profile.monitor_device if self.profile.monitoring else None),
        ]:
            if device_id is None:
                continue
            channels = 1 if kind == "input" else min(2, available[device_id]["output_channels"])
            validator = sd.check_input_settings if kind == "input" else sd.check_output_settings
            validator(
                device=device_id, channels=channels, dtype="float32", samplerate=self.profile.sample_rate
            )
        if self.profile.conversion:
            self.engine = WOkadaEngine(self.profile, self.store)
            report = self.engine.prepare()
            self.metrics.update(backend=report["backend"], engine_report=report)
            # Warm at the actual block size. Changing it afterwards resets the
            # upstream SOLA buffer and its crossfade on the first live request.
            warmup_times = []
            # Nonzero input exercises RVC even when the upstream silence detector
            # skips zero-valued blocks. No warmup audio reaches an output device.
            warmup = np.rint(
                np.sin(np.arange(self.profile.block_frames) * (2 * np.pi * 160 / self.profile.sample_rate)) * 2000
            ).astype(np.int16)
            for _ in range(5):
                try:
                    _, timing = self.engine.convert(warmup)
                    warmup_times.append(timing["engine_roundtrip_ms"])
                except RuntimeError:
                    if _ == 4:
                        raise
            block_ms = self.profile.block_frames / self.profile.sample_rate * 1000
            typical_ms = float(np.median(warmup_times[-3:]))
            self.metrics["engine_realtime_ratio"] = typical_ms / block_ms
            if typical_ms >= block_ms:
                raise RuntimeError(
                    f"Moteur trop lent pour ce réglage ({typical_ms:.0f} ms pour {block_ms:.0f} ms d’audio). "
                    "Augmentez la taille du bloc dans Settings ou utilisez un modèle ONNX avec DirectML."
                )
        try:

            def extra(device_id):
                if "WASAPI" in available[device_id]["host"]:
                    return sd.WasapiSettings(exclusive=False, auto_convert=False)
                return None

            self.streams.append(
                sd.InputStream(
                    device=self.profile.input_device,
                    channels=1,
                    samplerate=self.profile.sample_rate,
                    blocksize=0,
                    dtype="float32",
                    latency="low",
                    extra_settings=extra(self.profile.input_device),
                    callback=self._capture,
                )
            )
            self.streams.append(
                sd.OutputStream(
                    device=self.profile.output_device,
                    channels=min(2, available[self.profile.output_device]["output_channels"]),
                    samplerate=self.profile.sample_rate,
                    blocksize=0,
                    dtype="float32",
                    latency="low",
                    extra_settings=extra(self.profile.output_device),
                    callback=self._output,
                )
            )
            if self.profile.monitoring:
                self.streams.append(
                    sd.OutputStream(
                        device=self.profile.monitor_device,
                        channels=min(2, available[self.profile.monitor_device]["output_channels"]),
                        samplerate=self.profile.sample_rate,
                        blocksize=0,
                        dtype="float32",
                        latency="low",
                        extra_settings=extra(self.profile.monitor_device),
                        callback=self._monitor,
                    )
                )
            self.worker = threading.Thread(target=self._process, name="voxforge-inference", daemon=True)
            self.worker.start()
            for stream in reversed(self.streams):
                stream.start()
            self.started_at = time.time()
            self.ready = True
            self.metrics["capture_reported_ms"] = self.streams[0].latency * 1000
            self.metrics["playback_reported_ms"] = self.streams[1].latency * 1000
        except BaseException:
            self.close()
            raise

    def _capture(self, indata, frames, timing, status):
        if self.stop_event.is_set():
            return
        if status:
            self.metrics["input_overflows"] += 1
        # Let WASAPI use its own small device periods. Accumulate inference
        # blocks here instead of asking PortAudio to buffer two large blocks.
        position = 0
        now = time.perf_counter()
        while position < frames:
            if self.capture_buffer is None:
                try:
                    self.capture_buffer = self.pool.get_nowait()
                except queue.Empty:
                    self.metrics["capture_dropped"] += 1
                    return
                self.capture_started = now - (frames - position) / self.profile.sample_rate
            count = min(frames - position, self.profile.block_frames - self.capture_offset)
            np.copyto(self.capture_buffer[self.capture_offset:self.capture_offset + count],
                      indata[position:position + count, 0])
            self.capture_offset += count
            position += count
            if self.capture_offset == self.profile.block_frames:
                try:
                    self.captures.put_nowait((self.capture_buffer, self.capture_started))
                except queue.Full:
                    self.metrics["capture_dropped"] += 1
                    self.pool.put_nowait(self.capture_buffer)
                self.capture_buffer = None
                self.capture_offset = 0

    def _output(self, outdata, frames, timing, status):
        if status:
            self.metrics["output_status_incidents"] += 1
        self.playback.render(
            outdata,
            time.perf_counter(),
            self.stop_event.is_set() or self.profile.mute,
            generation=self.generation,
        )

    def _monitor(self, outdata, frames, timing, status):
        if status:
            self.metrics["monitor_status_incidents"] += 1
        self.monitor.render(
            outdata,
            time.perf_counter(),
            self.stop_event.is_set() or self.profile.mute,
            generation=self.generation,
        )

    def _process(self):
        while not self.stop_event.is_set():
            try:
                buffer, captured_at = self.captures.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                generation = self.generation
                profile = self.profile.model_copy(deep=True)
                started = time.perf_counter()
                samples, report = preprocess(buffer, profile, apply_gate=False)
                samples = self.dynamics.gate(samples, report["input_db"], profile)
                self.metrics.update(
                    input_db=report["input_db"],
                    preprocess_ms=(time.perf_counter() - started) * 1000,
                    waveform=samples[:: max(1, len(samples) // 64)][:64].tolist(),
                )
                self.metrics["clipped_samples"] += report["clipped_samples"]
                if profile.conversion:
                    pcm = np.rint(samples * 32767).astype(np.int16)
                    converted, timing = self.engine.convert(pcm)
                    samples = converted.astype(np.float32) / 32768
                    samples = self.dynamics.level_voice(samples, report["input_db"], profile)
                    self.metrics.update(timing)
                    self.metrics["voice_gain_db"] = self.dynamics.voice_gain_db
                output, clipped = limit_output(samples, profile.output_gain_db)
                self.metrics["clipped_samples"] += clipped
                self.metrics["output_db"] = dbfs(output)
                packet = Packet(output, captured_at, generation=generation)
                self.playback.put(packet)
                if profile.monitoring:
                    self.monitor.put(packet)
                self.metrics["processed_blocks"] += 1
            except BaseException as exc:
                self.metrics["error"] = str(exc)
                self.stop_event.set()
            finally:
                self.pool.put_nowait(buffer)

    def status(self) -> dict:
        active = self.ready and not self.stop_event.is_set() and all(stream.active for stream in self.streams)
        if self.ready and not active and not self.metrics["error"]:
            self.metrics["error"] = "Flux audio interrompu ou périphérique déconnecté."
            self.stop_event.set()
        return {
            **self.metrics,
            "running": active,
            "started_at": self.started_at,
            "conversion": self.profile.conversion,
            "mute": self.profile.mute,
            "buffer_ms": self.profile.block_frames / self.profile.sample_rate * 1000,
            "callback_to_output_ms": self.playback.last_age_ms,
            "output_underruns": self.playback.underruns,
            "output_dropped": self.playback.dropped,
            "monitor_underruns": self.monitor.underruns,
            "monitor_dropped": self.monitor.dropped,
            "capture_queue": self.captures.qsize(),
            "output_queue": self.playback.queue.qsize(),
            "playback_buffering": self.playback.priming,
            "playback_reserve_ms": self.playback.prefill * self.profile.block_frames / self.profile.sample_rate * 1000,
        }

    @windows_audio_thread()
    def close(self):
        self.stop_event.set()
        for stream in self.streams:
            try:
                stream.abort()
                stream.close()
            except Exception:
                pass
        self.streams.clear()
        if self.worker and self.worker is not threading.current_thread():
            self.worker.join(timeout=5)
        if self.engine:
            self.engine.close()
        self.ready = False


class AudioController:
    def __init__(self, store: Store):
        self.store = store
        self.session: AudioSession | None = None
        self.lock = threading.RLock()
        self.last_error: str | None = None

    def start(self, profile: Profile) -> dict:
        with self.lock:
            if self.session and self.session.status()["running"]:
                raise ValueError("Arrêtez le flux avant de changer de périphérique ou de modèle.")
            self.stop()
            session = AudioSession(profile, self.store)
            try:
                session.start()
            except BaseException as exc:
                session.close()
                self.last_error = str(exc)
                raise
            self.session = session
            self.last_error = None
            self.store.save_profile(profile)
            return session.status()

    def stop(self):
        with self.lock:
            if self.session:
                self.last_error = self.session.metrics.get("error")
                self.session.close()
                self.session = None

    def status(self):
        with self.lock:
            if self.session:
                return self.session.status()
            return {
                "running": False,
                "error": self.last_error,
                "waveform": [],
                "input_db": -120,
                "output_db": -120,
                "backend": "Arrêté",
                "total_loopback_ms": None,
            }

    def controls(self, mute: bool | None = None, conversion: bool | None = None):
        with self.lock:
            if not self.session or not self.session.status()["running"]:
                raise ValueError("Aucun flux actif.")
            if conversion and self.session.engine is None:
                raise ValueError("Redémarrez avec un modèle IA pour initialiser le moteur.")
            if mute is not None:
                self.session.profile.mute = mute
            if conversion is not None:
                self.session.profile.conversion = conversion
                self.session.generation += 1
            self.store.save_profile(self.session.profile)
            return self.session.status()
