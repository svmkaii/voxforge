"""Adapter for the inspected w-okada v1 protocol. No assumed v2 API."""

import base64
import os
import queue
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import numpy as np
import socketio

from .config import Profile
from .storage import Store

REFERENCE_COMMIT = "d8ef15799470193f7c8176ef471245753a656626"


class EngineError(RuntimeError):
    pass


def inspect_pipeline(info: dict) -> dict:
    pipeline = info.get("pipelineInfo")
    if not isinstance(pipeline, dict) or not isinstance(pipeline.get("inferencer"), dict):
        return {"initialized": False, "providers": [], "backend": "Non initialisé", "components": {}}
    inferencer = pipeline["inferencer"]
    providers = inferencer.get("onnxExecutionProvider", [])
    if not isinstance(providers, list) or not all(isinstance(item, str) for item in providers):
        raise EngineError("Rapport de fournisseurs ONNX invalide.")
    backend = (
        providers[0] if providers else f"{inferencer.get('inferencerType', 'PyTorch')} (GPU non vérifié)"
    )
    return {
        "initialized": True,
        "providers": providers,
        "backend": backend,
        "components": pipeline,
        "gpu_id": inferencer.get("gpu"),
        "proof": "Fournisseur déclaré par la session du moteur ; répartition des opérations non profilée.",
    }


class WOkadaEngine:
    def __init__(self, profile: Profile, store: Store | None = None):
        self.profile = profile
        self.store = store
        self.http = httpx.Client(
            base_url=profile.engine_url, timeout=30, trust_env=False, follow_redirects=False
        )
        self.socket: socketio.Client | None = None
        self.responses: queue.Queue = queue.Queue(maxsize=2)
        self.sequence = 0
        self.info: dict = {}
        self.lock = threading.Lock()

    def _json(self, response: httpx.Response) -> dict:
        response.raise_for_status()
        try:
            data = response.json()
        except ValueError as exc:
            raise EngineError("Réponse JSON invalide du moteur.") from exc
        if not isinstance(data, dict) or data.get("status") == "ERROR":
            raise EngineError(f"Commande refusée par le moteur : {str(data)[:200]}")
        return data

    def probe(self) -> dict:
        info = self._json(self.http.get("/info"))
        if info.get("status") != "OK" or not isinstance(info.get("modelSlots"), list):
            raise EngineError("Le serveur ne fournit pas le protocole w-okada v1 pris en charge.")
        self.info = info
        return {
            "connected": True,
            "reference_commit": REFERENCE_COMMIT,
            "slots": [slot for slot in info["modelSlots"] if slot.get("modelFile")],
            **inspect_pipeline(info),
        }

    def setting(self, key: str, value) -> dict:
        val = ("true" if value else "false") if isinstance(value, bool) else str(value)
        info = self._json(self.http.post("/update_settings", data={"key": key, "val": val}))
        if key not in info or str(info[key]).lower() != str(val).lower():
            # Numeric fields may be returned as float rather than int.
            if key not in info or not isinstance(value, (int, float)) or info[key] != value:
                raise EngineError(f"Le moteur n'a pas appliqué le paramètre {key}.")
        self.info = info
        return info

    def prepare(self):
        if self.store is None or not self.profile.model_id:
            raise EngineError("Importez et sélectionnez un modèle vocal autorisé.")
        model = self.store.model(self.profile.model_id)
        path = self.store.model_path(model)
        index = self.store.model_path(model, "index") if model.get("index_file") else None
        self.probe()
        optimize = model["format"] == "pth" and (
            self.profile.require_directml or self._radeon_engine()
        )
        if optimize:
            cached = self.store.optimized_path(model)
            if cached is None:
                # The trusted source must be selected in upstream before /onnx
                # exports it. CPU / float32 avoids requiring CUDA on a Radeon.
                self._prepare_model(model, path, index, require_directml=False, gpu_id=-1)
                cached = self._export_onnx(model)
            report = self._prepare_model({**model, "format": "onnx"}, cached, index)
        else:
            report = self._prepare_model(model, path, index)
        report.update(
            source_format=model["format"], execution_format="onnx" if optimize else model["format"],
            optimized=optimize, source_model_id=model["id"],
        )
        if self.profile.transport == "socketio":
            self._connect_socket()
        return report

    def _radeon_engine(self):
        if self.profile.gpu_id < 0:
            return False
        # Older v1 packages return an empty `gpus` list for DirectML. The ORT
        # provider list still exposes that this engine supports the AMD path.
        providers = self.info.get("onnxExecutionProviders", [])
        adapters = self.info.get("gpus", [])
        # Empty CUDA adapters on Windows is how this DirectML build reports a
        # Radeon. Our own ORT installation confirms DirectML is available.
        if sys.platform == "win32" and not adapters:
            import onnxruntime

            providers = onnxruntime.get_available_providers()
        return "DmlExecutionProvider" in providers and not any(
            "nvidia" in str(adapter.get("name", "")).lower() for adapter in adapters
        )

    def _export_onnx(self, model):
        result = self._json(self.http.get("/onnx", timeout=300))
        url = result.get("path", "")
        parts = urlsplit(url)
        if parts.scheme or parts.netloc or not parts.path.startswith("/tmp/") or ".." in parts.path:
            raise EngineError("Le moteur n’a pas fourni un export ONNX local valide.")
        handle, temporary = tempfile.mkstemp(suffix=".onnx")
        os.close(handle)
        temporary = Path(temporary)
        try:
            size = 0
            with self.http.stream("GET", url, timeout=300) as response:
                response.raise_for_status()
                with temporary.open("wb") as target:
                    for chunk in response.iter_bytes():
                        size += len(chunk)
                        if size > 2 * 1024**3:
                            raise EngineError("L’export ONNX dépasse 2 Go.")
                        target.write(chunk)
            return self.store.cache_onnx(model, temporary)
        finally:
            temporary.unlink(missing_ok=True)

    def _prepare_model(self, model, path, index, require_directml=None, gpu_id=None):
        if require_directml is None:
            require_directml = self.profile.require_directml
        self.probe()
        if self.info.get("enableServerAudio"):
            raise EngineError("Désactivez l'audio serveur dans w-okada : VOXFORGE gère les périphériques.")
        filename = f"voxforge-{model['id']}.{model['format']}"
        existing = next((slot for slot in self.info["modelSlots"] if slot.get("modelFile") == filename), None)
        if existing:
            slot_id = existing["slotIndex"]
        else:
            empty = next(
                (
                    slot
                    for slot in self.info["modelSlots"]
                    if not slot.get("modelFile")
                    and isinstance(slot.get("slotIndex"), int)
                    and slot["slotIndex"] >= 0
                ),
                None,
            )
            if empty is None:
                raise EngineError("Aucun emplacement libre ; aucun modèle existant ne sera remplacé.")
            slot_id = empty["slotIndex"]
            files = []
            for local_path, remote_name, kind in [
                (path, filename, "rvcModel"),
                (index, f"voxforge-{model['id']}.index", "rvcIndex"),
            ]:
                if local_path:
                    with local_path.open("rb") as source:
                        self._json(
                            self.http.post(
                                "/upload_file",
                                data={"filename": remote_name},
                                files={"file": (remote_name, source)},
                                timeout=300,
                            )
                        )
                    files.append({"name": remote_name, "kind": kind, "dir": ""})
            import json

            response = self.http.post(
                "/load_model",
                data={
                    "slot": str(slot_id),
                    "isHalf": "false",
                    "params": json.dumps(
                        {
                            "voiceChangerType": "RVC",
                            "slot": slot_id,
                            "isSampleMode": False,
                            "sampleId": "",
                            "files": files,
                            "params": {},
                        }
                    ),
                },
                timeout=300,
            )
            # This upstream endpoint returns null on success. Verify via /info instead.
            response.raise_for_status()
            self.probe()
            existing = next(
                (slot for slot in self.info["modelSlots"] if slot.get("slotIndex") == slot_id), {}
            )
            if existing.get("modelFile") != filename or existing.get("voiceChangerType") != "RVC":
                raise EngineError("Le moteur a rejeté le modèle ; consultez son journal.")
        if self.profile.index_rate and not index:
            raise EngineError("Le taux d'index nécessite un fichier .index associé.")
        # Reuse the live upstream session when the same model is already initialized.
        if self.info.get("modelSlotIndex") != slot_id or not inspect_pipeline(self.info)["initialized"]:
            self.setting("modelSlotIndex", slot_id)
        settings = {
            "passThrough": False,
            "gpu": self.profile.gpu_id if gpu_id is None else gpu_id,
            "tran": self.profile.pitch,
            "indexRatio": self.profile.index_rate,
            "protect": self.profile.protect,
            "f0Detector": self.profile.f0,
            "extraConvertSize": self.profile.context_frames,
            "inputSampleRate": self.profile.sample_rate,
            "outputSampleRate": self.profile.sample_rate,
            "crossFadeOverlapSize": min(1024, self.profile.block_frames // 4),
            # Live mode: reflecting the whole window triples upstream work and
            # causes GPU contention during games. Preserve the voiced context.
            "rvcQuality": 0,
            "silenceFront": 1,
            "silentThreshold": 0.00001,
        }
        for key, value in settings.items():
            if self.info.get(key) != value:
                self.setting(key, value)
        report = self.probe()
        if not report["initialized"]:
            raise EngineError("Pipeline RVC non initialisé (modèle, HuBERT ou F0 manquant).")
        if require_directml and report["providers"][:1] != ["DmlExecutionProvider"]:
            raise EngineError("DirectML demandé, mais la session RVC n'utilise pas ce fournisseur.")
        self.store.update_model(model["id"], validation="chargé_par_le_moteur")
        return report

    def _connect_socket(self):
        self.socket = socketio.Client(reconnection=False, request_timeout=3)

        @self.socket.on("response", namespace="/test")
        def response(message):
            try:
                self.responses.put_nowait(message)
            except queue.Full:
                pass

        self.socket.connect(
            self.profile.engine_url, namespaces=["/test"], transports=["websocket"], wait_timeout=5
        )

    def convert(self, pcm: np.ndarray) -> tuple[np.ndarray, dict]:
        if pcm.dtype != np.int16 or pcm.ndim != 1:
            raise EngineError("Le transport RVC exige du PCM mono int16.")
        with self.lock:
            self.sequence += 1
            stamp = self.sequence
            started = time.perf_counter()
            perf = []
            if self.socket:
                # Upstream event accepts a list, not a tuple of separate event arguments.
                self.socket.emit(
                    "request_message", [stamp, pcm.astype("<i2", copy=False).tobytes()], namespace="/test"
                )
                deadline = time.monotonic() + 3
                while True:
                    try:
                        message = self.responses.get(timeout=max(0, deadline - time.monotonic()))
                    except queue.Empty as exc:
                        raise EngineError("Le moteur n'a pas répondu dans les 3 secondes.") from exc
                    if not isinstance(message, list) or len(message) < 2:
                        raise EngineError("Réponse PCM du moteur invalide.")
                    if message[0] != stamp:
                        continue  # Ignore server-audio events with timestamp zero.
                    raw = message[1]
                    perf = message[2] if len(message) > 2 else []
                    break
            else:
                payload = {
                    "timestamp": stamp,
                    "buffer": base64.b64encode(pcm.astype("<i2", copy=False).tobytes()).decode("ascii"),
                }
                result = self._json(self.http.post("/test", json=payload, timeout=3))
                if result.get("timestamp") != stamp or not isinstance(result.get("changedVoiceBase64"), str):
                    raise EngineError("Réponse HTTP du moteur invalide.")
                raw = base64.b64decode(result["changedVoiceBase64"], validate=True)
            if not isinstance(raw, bytes) or len(raw) % 2:
                raise EngineError("Le moteur a renvoyé un format audio invalide.")
            output = np.frombuffer(raw, dtype="<i2").copy()
            if len(output) != len(pcm):
                raise EngineError(
                    "Le moteur n'a pas produit un bloc complet (pipeline en erreur ou en chargement)."
                )
            metrics = {"engine_roundtrip_ms": (time.perf_counter() - started) * 1000}
            if (
                isinstance(perf, list)
                and len(perf) >= 3
                and all(isinstance(item, (int, float)) and 0 <= item < 60 for item in perf[:3])
            ):
                metrics.update(
                    engine_pre_ms=perf[0] * 1000, engine_main_ms=perf[1] * 1000, engine_post_ms=perf[2] * 1000
                )
            return output, metrics

    def close(self):
        if self.socket:
            self.socket.disconnect()
            self.socket = None
        self.http.close()
