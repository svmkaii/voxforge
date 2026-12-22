import time

import numpy as np
import pytest
from voxforge.audio import AudioController, AudioSession, Packet, Playback, limit_output, preprocess
from voxforge.config import Profile
from voxforge.dynamics import SpeechDynamics
from voxforge.latency import correlate_delay


def test_gain_gate_mute_and_limiter():
    sample = np.ones(100, dtype=np.float32) * 0.1
    output, report = preprocess(sample, Profile(input_gain_db=6))
    np.testing.assert_allclose(output, sample * 10**0.3)
    assert -15 < report["input_db"] < -13
    muted, _ = preprocess(sample, Profile(mute=True))
    assert np.count_nonzero(muted) == 0
    silent, _ = preprocess(sample * 0.0001, Profile(gate_db=-50))
    assert np.count_nonzero(silent) == 0
    limited, clipped = limit_output(np.array([-2, 2, 0, np.nan]), 0)
    assert clipped == 2
    assert np.isfinite(limited).all()
    assert max(abs(limited)) <= 0.981


def test_bounded_playback_drops_oldest_and_preserves_partial_blocks():
    fifo = Playback(2)
    for number in (1, 2, 3):
        fifo.put(Packet(np.full(4, number, dtype=np.float32), 1))
    assert fifo.dropped == 1
    output = np.empty((3, 2), dtype=np.float32)
    fifo.render(output, 1.05)
    np.testing.assert_array_equal(output, np.full((3, 2), 2))
    fifo.render(output, 1.06)
    np.testing.assert_array_equal(output[:, 0], [2, 3, 3])
    fifo.render(output, 1.07)
    np.testing.assert_array_equal(output[:, 0], [3, 3, 0])
    assert fifo.underruns == 1
    assert fifo.last_age_ms == pytest.approx(70)


def test_muting_playback_always_outputs_silence():
    fifo = Playback(2)
    fifo.put(Packet(np.ones(5, dtype=np.float32), 0))
    output = np.empty((5, 2), dtype=np.float32)
    fifo.render(output, 0.1, silence=True)
    assert not output.any()


def test_playback_reserve_absorbs_a_late_inference_and_rebuffers_once():
    fifo = Playback(3, prefill=2)
    output = np.empty((4, 1), dtype=np.float32)
    fifo.render(output, 0)
    fifo.put(Packet(np.full(4, 0.1, dtype=np.float32), 0))
    fifo.render(output, 0.01)
    assert not output.any()
    assert fifo.underruns == 0  # Startup is buffering, not an audio incident.
    fifo.put(Packet(np.full(4, 0.2, dtype=np.float32), 0))
    fifo.render(output, 0.02)
    np.testing.assert_allclose(output, 0.1)
    # The next inference is late; the reserve still contains valid audio.
    fifo.render(output, 0.03)
    np.testing.assert_allclose(output, 0.2)
    fifo.put(Packet(np.full(4, 0.3, dtype=np.float32), 0))
    fifo.render(output, 0.04)
    np.testing.assert_allclose(output, 0.3)
    assert fifo.underruns == 0
    fifo.render(output, 0.05)
    assert fifo.underruns == 1
    for _ in range(3):
        fifo.render(output, 0.06)
    assert fifo.underruns == 1  # One starvation, not one incident per empty callback.
    assert fifo.priming


def test_mode_change_discards_old_natural_voice_packets():
    fifo = Playback(2)
    fifo.put(Packet(np.ones(4, dtype=np.float32), 0, generation=0))
    output = np.empty((2, 1), dtype=np.float32)
    fifo.render(output, 0.01, generation=0)
    fifo.put(Packet(np.full(4, 0.5, dtype=np.float32), 0, generation=1))
    fifo.render(output, 0.02, generation=1)
    np.testing.assert_allclose(output, 0.5)
    assert fifo.dropped == 1


def test_delay_estimation_rejects_no_signal_and_finds_sample_delay():
    rng = np.random.default_rng(3)
    probe = rng.normal(size=128)
    recording = np.r_[np.zeros(240), probe * 0.3, np.zeros(100)]
    measured = correlate_delay(probe, recording, 48000)
    assert measured["delay_ms"] == pytest.approx(5)
    assert measured["correlation"] == pytest.approx(1)
    with pytest.raises(ValueError, match="fiable"):
        correlate_delay(probe, np.zeros(512), 48000)


def test_worker_processes_actual_pcm_arrays_and_mutes_after_engine_error(store):
    session = AudioSession(Profile(conversion=False, block_frames=256), store)
    session.dynamics.gate_gain = 1.0  # Gate transitions are exercised separately.
    import threading

    session.worker = threading.Thread(target=session._process)
    session.worker.start()
    session.captures.put((np.full(256, 0.25, dtype=np.float32), time.perf_counter()))
    deadline = time.monotonic() + 2
    while session.metrics["processed_blocks"] == 0 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert session.metrics["processed_blocks"] == 1
    output = np.empty((256, 2), dtype=np.float32)
    session._output(output, 256, None, False)
    np.testing.assert_allclose(output, 0.25)

    class BrokenEngine:
        def convert(self, pcm):
            raise RuntimeError("GPU disconnected")

        def close(self):
            pass

    session.engine = BrokenEngine()
    session.profile.conversion = True
    session.captures.put((np.full(256, 0.4, dtype=np.float32), time.perf_counter()))
    assert session.stop_event.wait(2)
    assert session.metrics["error"] == "GPU disconnected"
    session._output(output, 256, None, False)
    assert not output.any()  # never leak natural voice on an inference error
    session.close()


def test_start_failure_releases_streams_and_engine(store, monkeypatch):
    closed = []

    class FailedSession:
        def __init__(self, *args):
            pass

        def start(self):
            raise RuntimeError("device busy")

        def close(self):
            closed.append(True)

    monkeypatch.setattr("voxforge.audio.AudioSession", FailedSession)
    controller = AudioController(store)
    with pytest.raises(RuntimeError, match="device busy"):
        controller.start(Profile())
    assert closed == [True]
    assert controller.status()["running"] is False
    assert controller.status()["error"] == "device busy"


def test_small_device_callbacks_form_complete_ordered_inference_blocks(store):
    session = AudioSession(Profile(conversion=False, block_frames=1024), store)
    signal = np.arange(2600, dtype=np.float32) / 10000
    at = 0
    for size in [480, 128, 1000, 512, 480]:
        session._capture(signal[at:at+size, None], size, None, False)
        at += size
    first, captured = session.captures.get_nowait()
    second, _ = session.captures.get_nowait()
    np.testing.assert_array_equal(first, signal[:1024])
    np.testing.assert_array_equal(second, signal[1024:2048])
    np.testing.assert_array_equal(session.capture_buffer[:552], signal[2048:])
    assert session.capture_offset == 552
    assert session.metrics['capture_dropped'] == 0
    assert captured <= time.perf_counter()
    session.close()


def test_speech_gate_preserves_word_endings_and_closes_smoothly():
    dynamics = SpeechDynamics(48000)
    profile = Profile(gate_db=-60)
    speech = np.full(4800, .1, np.float32)
    dynamics.gate(speech.copy(), -20, profile)
    tail = dynamics.gate(speech.copy(), -70, profile)
    assert tail.min() > .09  # Hold protects a quiet word ending.
    release = dynamics.gate(speech.copy(), -70, profile)
    assert release[0] > release[-1] > 0
    assert abs(float(release[0] - tail[-1])) < .001
    muted = dynamics.gate(speech.copy(), -20, profile.model_copy(update={'mute': True}))
    assert not muted.any()


def test_gate_hold_survives_blocks_longer_than_the_hold():
    dynamics = SpeechDynamics(48000)
    profile = Profile(gate_db=-60)
    block = np.full(8192, .1, np.float32)
    dynamics.gate(block.copy(), -20, profile)
    tail = dynamics.gate(block.copy(), -70, profile)
    assert tail[:7200].min() > .099
    assert .07 < tail[-1] < .09
    assert dynamics.gate_hold == 0


def test_model_leveling_is_smooth_bounded_and_does_not_chase_silence():
    dynamics = SpeechDynamics(48000)
    profile = Profile()
    weak = np.full(4800, .005, np.float32)
    first = dynamics.level_voice(weak, -24, profile)
    for _ in range(8):
        output = dynamics.level_voice(weak, -24, profile)
    assert output.mean() > weak.mean() * 8
    assert first[0] < first[-1]
    before = dynamics.voice_gain
    assert not dynamics.level_voice(np.zeros(4800, np.float32), -90, profile).any()
    assert dynamics.voice_gain == before
    dynamics.level_voice(weak / 100, -55, profile)
    assert dynamics.voice_gain == before  # Do not chase background ambience.
    np.testing.assert_array_equal(dynamics.level_voice(weak, -24, profile.model_copy(
        update={'voice_leveling': False})), weak)
