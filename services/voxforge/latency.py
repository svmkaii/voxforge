import numpy as np

from .audio import sounddevice


def correlate_delay(probe: np.ndarray, recording: np.ndarray, sample_rate: int) -> dict:
    if len(recording) < len(probe) or not np.isfinite(recording).all():
        raise ValueError("Enregistrement invalide pour la mesure.")
    size = 1 << (len(probe) + len(recording) - 1).bit_length()
    correlation = np.fft.irfft(np.fft.rfft(recording, size) * np.fft.rfft(probe[::-1], size), size)
    valid = correlation[len(probe) - 1 : len(recording)]
    offset = int(np.argmax(np.abs(valid)))
    window = recording[offset : offset + len(probe)]
    denominator = float(np.linalg.norm(probe) * np.linalg.norm(window))
    confidence = abs(float(valid[offset])) / max(denominator, 1e-12)
    if confidence < 0.65 or float(np.max(np.abs(window))) < 1e-4:
        raise ValueError("Aucun retour de boucle fiable détecté ; vérifiez le câblage.")
    return {
        "offset_samples": offset,
        "delay_ms": offset / sample_rate * 1000,
        "correlation": min(1, confidence),
    }


def routing_loopback(capture_device: int, output_device: int, sample_rate: int = 48000) -> dict:
    """Explicit diagnostic, no active conversion. Use VB-CABLE playback/capture pair."""
    sd = sounddevice()
    rng = np.random.default_rng(42)
    probe = (rng.standard_normal(sample_rate // 10) * 0.025).astype(np.float32)
    probe *= np.hanning(len(probe)).astype(np.float32)
    prefix = sample_rate // 4
    signal = np.concatenate(
        (np.zeros(prefix, dtype=np.float32), probe, np.zeros(sample_rate, dtype=np.float32))
    )
    recording = sd.playrec(
        signal,
        samplerate=sample_rate,
        channels=1,
        dtype="float32",
        device=(capture_device, output_device),
        blocking=True,
    )[:, 0]
    measurement = correlate_delay(probe, recording, sample_rate)
    delay_ms = (measurement["offset_samples"] - prefix) / sample_rate * 1000
    if delay_ms < 0:
        raise ValueError("Synchronisation de capture invalide ; recommencez avec un vrai chemin de boucle.")
    return {
        "routing_loopback_ms": delay_ms,
        "correlation": measurement["correlation"],
        "total_loopback_ms": None,
        "scope": "Boucle périphériques sans IA. Ne mesure ni la conversion RVC ni Discord.",
    }
