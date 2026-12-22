"""Real file conversion through the same RVC transport used by the live worker."""

import statistics
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr

from .config import Profile
from .audio import limit_output, preprocess
from .dynamics import SpeechDynamics
from .engine import EngineError, WOkadaEngine
from .storage import Store


def convert_file(source: Path, destination: Path, profile: Profile, store: Store) -> dict:
    if source.resolve() == destination.resolve():
        raise ValueError("La sortie doit être distincte de l'enregistrement d'origine.")
    if source.suffix.lower() not in {".wav", ".flac"} or destination.suffix.lower() != ".wav":
        raise ValueError("Test vocal : entrée WAV/FLAC, sortie WAV.")
    details = sf.info(source)
    if not 0 < details.duration <= 60:
        raise ValueError("Le test vocal accepte un extrait de 1 échantillon à 60 secondes.")
    data, rate = sf.read(source, dtype="float32", always_2d=True)
    audio = data.mean(axis=1)
    if not np.isfinite(audio).all() or np.max(np.abs(audio)) < 1e-4:
        raise ValueError("L'extrait ne contient pas de signal exploitable.")
    if rate != profile.sample_rate:
        audio = soxr.resample(audio, rate, profile.sample_rate, quality="HQ")
    engine = WOkadaEngine(profile, store)
    try:
        report = engine.prepare()
        # Match live inference size and exercise the model with actual speech.
        warm = audio[:profile.block_frames]
        warm = np.pad(warm, (0, profile.block_frames - len(warm)))
        warmup = np.rint(np.clip(warm, -1, 1) * 32767).astype(np.int16)
        for attempt in range(5):
            try:
                engine.convert(warmup)
                break
            except EngineError:
                if attempt == 4:
                    raise
        outputs = []
        timings = []
        dynamics = SpeechDynamics(profile.sample_rate)
        for offset in range(0, len(audio), profile.block_frames):
            block = audio[offset : offset + profile.block_frames]
            if len(block) < profile.block_frames:
                block = np.pad(block, (0, profile.block_frames - len(block)))
            block, levels = preprocess(block, profile, apply_gate=False)
            block = dynamics.gate(block, levels["input_db"], profile)
            pcm = np.rint(block * 32767).astype(np.int16)
            converted, metrics = engine.convert(pcm)
            voice = dynamics.level_voice(converted.astype(np.float32) / 32768, levels["input_db"], profile)
            output, _ = limit_output(voice, profile.output_gain_db)
            outputs.append(output)
            timings.append(metrics["engine_roundtrip_ms"])
        output = np.concatenate(outputs)[: len(audio)]
        if not np.any(output):
            raise EngineError("La sortie IA est entièrement silencieuse. Le modèle n'est pas validé.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        sf.write(destination, output, profile.sample_rate, subtype="PCM_16")
        store.update_model(profile.model_id, validation="fichier_converti_qualité_à_écouter")
        return {
            "output_path": str(destination),
            "duration_seconds": len(output) / profile.sample_rate,
            "sample_rate": profile.sample_rate,
            "backend": report["backend"],
            "providers": report["providers"],
            "mean_roundtrip_ms": statistics.mean(timings),
            "max_roundtrip_ms": max(timings),
            "block_ms": profile.block_frames / profile.sample_rate * 1000,
            "blocks": len(timings),
            "quality_verified": False,
            "scope": "Inférence du moteur sur un fichier. Écoute humaine requise ; temps réel matériel non testé.",
        }
    finally:
        engine.close()
