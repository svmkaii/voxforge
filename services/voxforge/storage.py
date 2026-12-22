import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

import onnxruntime as ort

from .config import Profile


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_onnx(path: Path) -> dict:
    """Validate the specific w-okada RVC graph contract, not arbitrary ONNX files."""
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
    inputs = {item.name: item for item in session.get_inputs()}
    required = {"feats", "p_len", "pitch", "pitchf", "sid"}
    if set(inputs) != required or "audio" not in {item.name for item in session.get_outputs()}:
        raise ValueError("Ce graphe n'utilise pas le contrat RVC ONNX avec F0 de w-okada.")
    expected_types = {
        "p_len": "tensor(int64)",
        "pitch": "tensor(int64)",
        "pitchf": "tensor(float)",
        "sid": "tensor(int64)",
    }
    if any(inputs[name].type != dtype for name, dtype in expected_types.items()):
        raise ValueError("Types de tenseurs RVC incompatibles.")
    if inputs["feats"].type not in {"tensor(float)", "tensor(float16)"}:
        raise ValueError("Type de caractéristiques vocales incompatible.")
    metadata = json.loads(session.get_modelmeta().custom_metadata_map.get("metadata", "{}"))
    if (
        metadata.get("embChannels") not in (256, 768)
        or metadata.get("samplingRate") not in (32000, 40000, 48000)
        or metadata.get("f0") not in (True, 1)
        or metadata.get("version") not in ("1", "2", "2.1", "2.2")
    ):
        raise ValueError("Métadonnées RVC manquantes ou non prises en charge ; réexportez avec le moteur.")
    return metadata


class Store:
    def __init__(self, root: Path):
        self.root = root
        (root / "models").mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(root / "voxforge.sqlite3", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS profiles(name TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS models(id TEXT PRIMARY KEY, data TEXT NOT NULL);
        """)
        self.db.commit()

    def profile(self, name: str = "default") -> Profile:
        with self.lock:
            row = self.db.execute("SELECT data FROM profiles WHERE name=?", (name,)).fetchone()
        return Profile.model_validate_json(row[0]) if row else Profile()

    def save_profile(self, profile: Profile, name: str = "default"):
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO profiles VALUES(?, ?)", (name, profile.model_dump_json()))

    def profiles(self) -> list[str]:
        with self.lock:
            return [row[0] for row in self.db.execute("SELECT name FROM profiles ORDER BY name")]

    def models(self) -> list[dict]:
        with self.lock:
            return [json.loads(row[0]) for row in self.db.execute("SELECT data FROM models")]

    def model(self, model_id: str) -> dict:
        with self.lock:
            row = self.db.execute("SELECT data FROM models WHERE id=?", (model_id,)).fetchone()
        if not row:
            raise ValueError("Modèle introuvable.")
        return json.loads(row[0])

    def model_path(self, model: dict, kind: str = "model") -> Path:
        name = model["file"] if kind == "model" else model.get("index_file")
        if not name:
            raise ValueError("Ce modèle n'a pas d'index.")
        path = self.root / "models" / model["id"] / name
        expected = model["sha256"] if kind == "model" else model["index_sha256"]
        if not path.is_file() or sha256(path) != expected:
            raise ValueError("L'intégrité du modèle ou de l'index a changé ; réimportez le fichier.")
        return path

    def import_model(
        self,
        source: Path,
        name: str,
        provenance: str,
        authorized: bool,
        trusted_pth: bool = False,
        index: Path | None = None,
        category: str = "Personnelle",
    ) -> dict:
        if not authorized or not provenance.strip():
            raise ValueError("Une provenance et une autorisation sont requises.")
        suffix = source.suffix.lower()
        if suffix not in {".onnx", ".pth"} or not source.is_file():
            raise ValueError("Choisissez un fichier RVC .onnx ou .pth existant.")
        if source.stat().st_size > 2 * 1024**3 or not source.stat().st_size:
            raise ValueError("Taille de modèle non prise en charge (1 octet à 2 Go).")
        if suffix == ".pth" and not trusted_pth:
            raise ValueError(
                "Un .pth peut exécuter du code dans le moteur : confirmez sa source de confiance."
            )
        if index and (index.suffix.lower() != ".index" or not index.is_file()):
            raise ValueError("Index RVC invalide.")
        model_id = uuid.uuid4().hex
        destination = self.root / "models" / model_id
        destination.mkdir()
        try:
            target = destination / ("voice" + suffix)
            shutil.copyfile(source, target)
            metadata = validate_onnx(target) if suffix == ".onnx" else {}
            model = {
                "id": model_id,
                "name": name.strip() or source.stem,
                "file": target.name,
                "format": suffix[1:],
                "size": target.stat().st_size,
                "sha256": sha256(target),
                "provenance": provenance.strip(),
                "authorized": True,
                "category": category,
                "synthetic_label": "Voix synthétique / parodie"
                if category == "Parodie"
                else "Voix synthétique",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "metadata": metadata,
                "favorite": False,
                "validation": "structure_validée" if suffix == ".onnx" else "à_valider_par_le_moteur",
            }
            if index:
                shutil.copyfile(index, destination / "voice.index")
                model.update(index_file="voice.index", index_sha256=sha256(destination / "voice.index"))
            with self.lock, self.db:
                self.db.execute("INSERT INTO models VALUES (?, ?)", (model_id, json.dumps(model)))
            return model
        except BaseException:
            shutil.rmtree(destination)
            raise

    def optimized_path(self, model: dict) -> Path | None:
        cached = model.get("optimized_onnx", {})
        if cached.get("source_sha256") != model["sha256"]:
            return None
        path = self.root / "models" / model["id"] / "optimized.onnx"
        if path.is_file() and sha256(path) == cached.get("sha256"):
            return path
        return None

    def cache_onnx(self, model: dict, source: Path) -> Path:
        # Only a validated export of this exact source may be reused. Keep the
        # original .pth and its library identity; the execution copy is internal.
        metadata = validate_onnx(source)
        destination = self.root / "models" / model["id"] / "optimized.onnx"
        handle, temporary = tempfile.mkstemp(suffix=".onnx", dir=destination.parent)
        os.close(handle)
        temporary = Path(temporary)
        try:
            shutil.copyfile(source, temporary)
            digest = sha256(temporary)
            temporary.replace(destination)
            self.update_model(model["id"], optimized_onnx={
                "source_sha256": model["sha256"], "sha256": digest, "metadata": metadata,
            })
        finally:
            temporary.unlink(missing_ok=True)
        return destination

    def update_model(self, model_id: str, **changes) -> dict:
        with self.lock:
            model = self.model(model_id)
            model.update(changes)
            with self.db:
                self.db.execute("UPDATE models SET data=? WHERE id=?", (json.dumps(model), model_id))
        return model

    def delete_model(self, model_id: str):
        model = self.model(model_id)
        with self.lock, self.db:
            self.db.execute("DELETE FROM models WHERE id=?", (model_id,))
        shutil.rmtree(self.root / "models" / model["id"], ignore_errors=True)

    def close(self):
        self.db.close()
