"""Own the local RVC server for the lifetime of the desktop service."""

import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import psutil

from .config import Profile
from .onnx_tuning import realtime_contentvec


class WindowsJob:
    """The OS terminates our engine if the owning service is forcibly killed."""

    def __init__(self, pid: int):
        import ctypes
        from ctypes import wintypes

        class BasicLimits(ctypes.Structure):
            _fields_ = [
                ("process_time", ctypes.c_longlong), ("job_time", ctypes.c_longlong),
                ("flags", wintypes.DWORD), ("min_ws", ctypes.c_size_t), ("max_ws", ctypes.c_size_t),
                ("active_processes", wintypes.DWORD), ("affinity", ctypes.c_size_t),
                ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD),
            ]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [
                ("basic", BasicLimits), ("io", ctypes.c_ulonglong * 6),
                ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t),
            ]

        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self.kernel.CreateJobObjectW.restype = wintypes.HANDLE
        self.kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        self.kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self.kernel.OpenProcess.restype = wintypes.HANDLE
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.handle = self.kernel.CreateJobObjectW(None, None)
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        process = self.kernel.OpenProcess(0x0101, False, pid)
        try:
            if not self.handle or not process:
                raise ctypes.WinError(ctypes.get_last_error())
            if not self.kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
                raise ctypes.WinError(ctypes.get_last_error())
            if not self.kernel.AssignProcessToJobObject(self.handle, process):
                raise ctypes.WinError(ctypes.get_last_error())
        except BaseException:
            self.close()
            raise
        finally:
            if process:
                self.kernel.CloseHandle(process)

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def engine_directory() -> Path | None:
    override = os.environ.get("VOXFORGE_ENGINE_DIR")
    candidates = [Path(override)] if override else []
    candidates += [
        Path(sys.executable).parent / "engine",
        Path(sys.executable).parent.parent / "engine",
        Path(__file__).resolve().parents[2] / ".local/wokada-v1/MMVCServerSIO",
    ]
    return next((path.resolve() for path in candidates if (path / "MMVCServerSIO.exe").is_file()), None)


class EngineRuntime:
    def __init__(self, state_dir: Path, directory: Path | None = None):
        self.directory = directory or engine_directory()
        self.state_dir = state_dir / "engine"
        self.child: subprocess.Popen | None = None
        self.job: WindowsJob | None = None
        self.lock = threading.Lock()
        self.stopping = threading.Event()
        self.state = "Arrêté"
        self.error: str | None = None

    def status(self):
        return {"state": self.state, "error": self.error, "managed": self.child is not None}

    def _probe(self, client):
        try:
            response = client.get("/info")
            response.raise_for_status()
            info = response.json()
            return info.get("status") == "OK" and isinstance(info.get("modelSlots"), list)
        except (httpx.HTTPError, ValueError, AttributeError):
            return False

    def ensure(self, url: str):
        # Validate before spawning, even when called outside the API.
        url = Profile(engine_url=url).engine_url
        with self.lock:
            if self.stopping.is_set():
                raise RuntimeError("L’application se ferme.")
            with httpx.Client(base_url=url, timeout=0.5, trust_env=False, follow_redirects=False) as client:
                if self._probe(client):
                    self.state = "Prêt"
                    self.error = None
                    return
                if not self.directory:
                    raise RuntimeError("Moteur intégré absent. Le dossier engine doit accompagner VOXFORGE AI.exe.")
                port = urlsplit(url).port or 80
                # Refuse an occupied port rather than starting another server behind it.
                if self.child is None or self.child.poll() is not None:
                    with socket.socket() as check:
                        try:
                            check.bind(("127.0.0.1", port))
                        except OSError as exc:
                            raise RuntimeError(f"Le port local {port} est occupé par un autre service.") from exc
                    self.state_dir.mkdir(parents=True, exist_ok=True)
                    models = self.state_dir / "models"
                    models.mkdir(exist_ok=True)  # Avoid upstream sample downloads.
                    contentvec = realtime_contentvec(
                        self.directory / "pretrain/content_vec_500.onnx", self.state_dir / "onnx"
                    )
                    args = [
                        str(self.directory / "MMVCServerSIO.exe"), "-p", str(port),
                        # v1's HTTP entry point opens its Electron client. Its in-process
                        # server branch accepts empty TLS paths: uvicorn then serves HTTP
                        # without launching Electron. Verified on v1.5.3.18a.
                        "--https", "true", "--httpsSelfSigned", "false",
                        "--httpsKey=", "--httpsCert=", "--test_connect", "127.0.0.1",
                        "--host", "127.0.0.1", "--model_dir", str(models),
                        "--content_vec_500_onnx_on", "true",
                    ]
                    for key, relative in {
                        "content_vec_500": "checkpoint_best_legacy_500.pt",
                        "content_vec_500_onnx": "content_vec_500.onnx",
                        "hubert_base": "hubert_base.pt", "hubert_base_jp": "rinna_hubert_base_jp.pt",
                        "hubert_soft": "hubert/hubert-soft-0d54a1f4.pt", "whisper_tiny": "whisper_tiny.pt",
                        "nsf_hifigan": "nsf_hifigan/model", "crepe_onnx_full": "crepe_onnx_full.onnx",
                        "crepe_onnx_tiny": "crepe_onnx_tiny.onnx", "rmvpe": "rmvpe.pt",
                        "rmvpe_onnx": "rmvpe.onnx",
                    }.items():
                        path = contentvec if key == "content_vec_500_onnx" else self.directory / "pretrain" / relative
                        args.extend(["--" + key, str(path)])
                    # Store settings and uploaded voices outside the installation directory.
                    environment = os.environ.copy()
                    # Small realtime feature batches suffer from OpenMP thread
                    # fan-out, especially during FAISS retrieval on Windows.
                    environment.setdefault("OMP_NUM_THREADS", "2")
                    environment.setdefault("MKL_NUM_THREADS", "2")
                    # v1 does not expose ORT's CPU thread options. Read them from
                    # the cached ContentVec graph instead of modifying upstream.
                    environment["ORT_LOAD_CONFIG_FROM_MODEL"] = "1"
                    with (self.state_dir / "server.log").open("ab") as logfile:
                        self.child = subprocess.Popen(
                            args, cwd=self.state_dir, stdin=subprocess.DEVNULL,
                            stdout=logfile, stderr=logfile,
                            env=environment,
                            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
                        )
                    if sys.platform == "win32":
                        try:
                            self.job = WindowsJob(self.child.pid)
                        except BaseException:
                            self.child.kill()
                            self.child.wait()
                            raise
                self.state = "Démarrage du moteur…"
                deadline = time.monotonic() + 120
                while not self.stopping.wait(0.25):
                    if self._probe(client):
                        self.state = "Prêt"
                        self.error = None
                        return
                    if self.child.poll() is not None:
                        raise RuntimeError(f"Le moteur s’est arrêté. Consultez {self.state_dir / 'server.log'}")
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Le moteur ne répond pas après 120 secondes. Consultez son journal.")
                raise RuntimeError("Démarrage du moteur annulé.")

    def start_background(self, url: str):
        def start():
            try:
                self.ensure(url)
            except Exception as exc:
                self.error = str(exc)
                self.state = "Erreur moteur"

        thread = threading.Thread(target=start, name="voxforge-engine", daemon=True)
        thread.start()
        return thread

    def close(self):
        self.stopping.set()
        with self.lock:
            if self.child and self.child.poll() is None:
                try:
                    process = psutil.Process(self.child.pid)
                    children = process.children(recursive=True)
                    for child in children:
                        try:
                            child.terminate()
                        except psutil.NoSuchProcess:
                            pass
                    process.terminate()
                    _, alive = psutil.wait_procs([process, *children], timeout=3)
                    for child in alive:
                        child.kill()
                    self.child.wait(timeout=3)
                except (psutil.NoSuchProcess, subprocess.TimeoutExpired):
                    pass
            self.child = None
            if self.job:
                self.job.close()
                self.job = None
            self.state = "Arrêté"
