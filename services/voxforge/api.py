import argparse
import contextlib
import json
import logging
import os
import secrets
import socket
import tempfile
import threading
import time
import zipfile
from pathlib import Path

import httpx
import psutil
import sounddevice as sd
import uvicorn
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from . import __version__
from .audio import AudioController, devices
from .config import Profile, data_directory
from .diagnostics import onnx_probe, report
from .engine import WOkadaEngine
from .latency import routing_loopback
from .offline import convert_file
from .runtime import EngineRuntime
from .storage import Store

log = logging.getLogger("voxforge")


class ModelImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str
    name: str
    provenance: str
    authorized: bool
    trusted_pth: bool = False
    index_path: str | None = None
    category: str = "Personnelle"


class ModelEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=120)
    favorite: bool | None = None
    description: str | None = Field(default=None, max_length=2000)
    category: str | None = Field(default=None, max_length=80)


class Controls(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mute: bool | None = None
    conversion: bool | None = None


class Probe(BaseModel):
    provider: str = "CPUExecutionProvider"
    gpu_id: int = Field(default=0, ge=0, le=15)


class Loopback(BaseModel):
    capture_device: int = Field(ge=0)
    output_device: int = Field(ge=0)
    sample_rate: int = 48000


class FileConversion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str
    destination: str
    profile: Profile


def create_app(
    root: Path | None = None, token: str | None = None, ui: Path | None = None, managed_engine: bool = False
) -> FastAPI:
    store = Store(root or data_directory())
    audio = AudioController(store)
    access_token = token or secrets.token_urlsafe(32)
    process = psutil.Process()
    process.cpu_percent()
    done = threading.Event()
    runtime = EngineRuntime(store.root) if managed_engine else None

    def watchdog():
        while not done.wait(0.5):
            try:
                status = audio.status()
                if status.get("error") and not status["running"] and audio.session:
                    audio.stop()
            except Exception:
                log.exception("Surveillance du flux audio")

    @contextlib.asynccontextmanager
    async def lifespan(app):
        thread = threading.Thread(target=watchdog, daemon=True)
        thread.start()
        if runtime:
            runtime.start_background(store.profile().engine_url)
        try:
            yield
        finally:
            done.set()
            thread.join(timeout=2)
            audio.stop()
            if runtime:
                runtime.close()
            store.close()

    app = FastAPI(
        title="VOXFORGE AI",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.store = store
    app.state.audio = audio
    app.state.access_token = access_token
    app.state.runtime = runtime

    @app.middleware("http")
    async def protect(request: Request, call_next):
        host = request.headers.get("host", "").split(":")[0]
        if host not in {"127.0.0.1", "localhost", "testserver"}:
            from fastapi.responses import JSONResponse

            return JSONResponse({"detail": "Hôte local requis."}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self' ipc: http://ipc.localhost; object-src 'none'; "
            "base-uri 'self'; frame-ancestors 'none'"
        )
        return response

    def authenticate(request: Request):
        value = request.headers.get("x-voxforge-token", "")
        if not secrets.compare_digest(value, access_token):
            raise HTTPException(401, "Session locale requise. Lancez VOXFORGE avec son script.")
        origin = request.headers.get("origin")
        if origin and origin != f"http://{request.headers.get('host')}":
            raise HTTPException(403, "Origine différente du service local.")

    def inactive():
        if audio.status()["running"]:
            raise HTTPException(409, "Arrêtez le flux avant cette opération.")

    @app.exception_handler(sd.PortAudioError)
    async def audio_unavailable(request, exc):
        from fastapi.responses import JSONResponse

        return JSONResponse(
            {"detail": "Impossible d'ouvrir le périphérique audio. Sélectionnez les entrées "
             "Windows WASAPI du microphone et de la sortie, à 48 kHz, puis réessayez. "
             f"Détail du pilote : {exc}"},
            status_code=503,
        )

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        from fastapi.responses import JSONResponse

        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(RuntimeError)
    async def unavailable(request, exc):
        from fastapi.responses import JSONResponse

        return JSONResponse({"detail": str(exc)}, status_code=503)

    @app.exception_handler(httpx.HTTPError)
    async def engine_unreachable(request, exc):
        from fastapi.responses import JSONResponse

        return JSONResponse({"detail": f"Moteur local inaccessible : {str(exc)[:250]}"}, status_code=503)

    @app.exception_handler(Exception)
    async def failure(request, exc):
        log.exception("Échec de l'opération %s", request.url.path, exc_info=exc)
        from fastapi.responses import JSONResponse

        return JSONResponse({"detail": f"{type(exc).__name__}: {str(exc)[:300]}"}, status_code=500)

    secured = [Depends(authenticate)]

    @app.get("/api/health", dependencies=secured)
    def health():
        return {"ok": True, "version": __version__}

    @app.get("/api/devices", dependencies=secured)
    def get_devices():
        return devices()

    @app.get("/api/status", dependencies=secured)
    def status():
        return {
            **audio.status(),
            "process_cpu_percent": process.cpu_percent(),
            "process_ram_bytes": process.memory_info().rss,
            "gpu_usage_percent": None,
            "gpu_vram_used_bytes": None,
            "engine_runtime": runtime.status() if runtime else None,
        }

    @app.get("/api/profile", dependencies=secured)
    def profile():
        return store.profile().model_dump()

    @app.put("/api/profile", dependencies=secured)
    def save_profile(value: Profile):
        inactive()
        store.save_profile(value)
        return value.model_dump()

    @app.get("/api/profiles", dependencies=secured)
    def profiles():
        return store.profiles()

    @app.put("/api/profiles/{name}", dependencies=secured)
    def save_named_profile(name: str, value: Profile):
        if not 1 <= len(name) <= 80:
            raise ValueError("Nom de profil invalide.")
        store.save_profile(value, name)
        return {"saved": name}

    @app.get("/api/profiles/{name}", dependencies=secured)
    def load_named_profile(name: str):
        if name not in store.profiles():
            raise HTTPException(404, "Profil introuvable.")
        return store.profile(name).model_dump()

    @app.post("/api/audio/start", dependencies=secured)
    def start(value: Profile):
        if value.conversion and runtime:
            runtime.ensure(value.engine_url)
        return audio.start(value)

    @app.post("/api/audio/stop", dependencies=secured)
    def stop():
        audio.stop()
        return audio.status()

    @app.post("/api/shutdown", dependencies=secured)
    def shutdown():
        audio.stop()
        if runtime:
            runtime.close()
        return {"ok": True}

    @app.patch("/api/audio/controls", dependencies=secured)
    def controls(value: Controls):
        return audio.controls(**value.model_dump())

    @app.get("/api/models", dependencies=secured)
    def models():
        return store.models()

    @app.post("/api/models/import", dependencies=secured)
    def import_model(value: ModelImport):
        inactive()
        return store.import_model(
            Path(value.path),
            value.name,
            value.provenance,
            value.authorized,
            value.trusted_pth,
            Path(value.index_path) if value.index_path else None,
            value.category,
        )

    @app.post("/api/models/upload", dependencies=secured)
    def upload_model(
        file: UploadFile = File(...),
        name: str = Form(...),
        provenance: str = Form(...),
        authorized: bool = Form(...),
        trusted_pth: bool = Form(False),
        category: str = Form("Personnelle"),
    ):
        inactive()
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in {".onnx", ".pth"}:
            raise ValueError("Format de modèle invalide.")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / ("upload" + suffix)
            total = 0
            with path.open("wb") as destination:
                while chunk := file.file.read(1024 * 1024):
                    total += len(chunk)
                    if total > 2 * 1024**3:
                        raise HTTPException(413, "Modèle supérieur à 2 Go.")
                    destination.write(chunk)
            return store.import_model(path, name, provenance, authorized, trusted_pth, category=category)

    @app.patch("/api/models/{model_id}", dependencies=secured)
    def edit_model(model_id: str, value: ModelEdit):
        return store.update_model(model_id, **value.model_dump(exclude_none=True))

    @app.delete("/api/models/{model_id}", dependencies=secured)
    def delete_model(model_id: str):
        inactive()
        store.delete_model(model_id)
        return {"deleted": model_id}

    @app.get("/api/models/{model_id}/export", dependencies=secured)
    def export_model(model_id: str):
        model = store.model(model_id)
        source = store.model_path(model)
        handle, filename = tempfile.mkstemp(suffix=".zip")
        os.close(handle)
        from starlette.background import BackgroundTask

        try:
            with zipfile.ZipFile(filename, "w", zipfile.ZIP_STORED) as archive:
                archive.write(source, source.name)
                if model.get("index_file"):
                    archive.write(store.model_path(model, "index"), "voice.index")
                archive.writestr("provenance.json", json.dumps(model, ensure_ascii=False, indent=2))
            return FileResponse(
                filename,
                filename=f"voxforge-{model_id}.zip",
                background=BackgroundTask(Path(filename).unlink, missing_ok=True),
            )
        except BaseException:
            Path(filename).unlink(missing_ok=True)
            raise

    @app.post("/api/engine/probe", dependencies=secured)
    def engine_probe(value: Profile):
        inactive()
        if runtime:
            runtime.ensure(value.engine_url)
        engine = WOkadaEngine(value, store)
        try:
            return engine.probe()
        finally:
            engine.close()

    @app.post("/api/engine/load", dependencies=secured)
    def engine_load(value: Profile):
        inactive()
        if runtime:
            runtime.ensure(value.engine_url)
        engine = WOkadaEngine(value, store)
        try:
            return engine.prepare()
        finally:
            engine.close()

    @app.get("/api/diagnostics", dependencies=secured)
    def diagnostics():
        return report()

    @app.post("/api/engine/convert-file", dependencies=secured)
    def file_conversion(value: FileConversion):
        inactive()
        if runtime:
            runtime.ensure(value.profile.engine_url)
        return convert_file(Path(value.source), Path(value.destination), value.profile, store)

    @app.post("/api/diagnostics/onnx", dependencies=secured)
    def provider_probe(value: Probe):
        inactive()
        return onnx_probe(value.provider, value.gpu_id)

    @app.post("/api/diagnostics/loopback", dependencies=secured)
    def loopback(value: Loopback):
        inactive()
        if value.sample_rate not in {24000, 48000}:
            raise ValueError("Fréquence de boucle non prise en charge.")
        available = {device["id"]: device for device in devices()}
        capture = available.get(value.capture_device)
        output = available.get(value.output_device)
        if not capture or not output or not capture["virtual_cable"] or not output["virtual_cable"]:
            raise ValueError("Ce test émet un signal : choisissez uniquement la paire VB-CABLE.")
        return routing_loopback(value.capture_device, value.output_device, value.sample_rate)

    if ui and (ui / "index.html").is_file():
        app.mount("/", StaticFiles(directory=ui, html=True), name="desktop")
    return app


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--token-stdin", action="store_true")
    parser.add_argument("--ui", type=Path)
    parser.add_argument("--parent-pid", type=int)
    args = parser.parse_args()
    if args.token_stdin:
        token = input().strip()
        if len(token) < 32:
            raise SystemExit("Jeton de session invalide.")
    else:
        token = secrets.token_urlsafe(32)
    listener = socket.socket()
    listener.bind(("127.0.0.1", args.port))
    listener.listen(128)
    port = listener.getsockname()[1]
    app = create_app(token=token, ui=args.ui, managed_engine=True)
    if args.parent_pid:

        def parent_watch():
            while psutil.pid_exists(args.parent_pid):
                time.sleep(1)
            app.state.audio.stop()
            app.state.runtime.close()
            os._exit(0)

        threading.Thread(target=parent_watch, daemon=True).start()
    if args.token_stdin:
        print(json.dumps({"port": port}), flush=True)
    else:
        print(f"Session locale : http://127.0.0.1:{port}/#token={token}", flush=True)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="info"))
    server.run(sockets=[listener])


if __name__ == "__main__":
    main()
