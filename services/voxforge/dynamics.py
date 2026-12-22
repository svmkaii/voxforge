"""Continuous gain envelopes; no lookahead and no pitch modification."""

import math

import numpy as np

from .config import Profile


class SpeechDynamics:
    def __init__(self, sample_rate: int):
        self.rate = sample_rate
        self.gate_gain = 0.0
        self.gate_hold = 0
        self.voice_gain = 1.0

    def _envelope(self, start, target, frames, seconds):
        decay = np.exp(-np.arange(1, frames + 1, dtype=np.float32) / (self.rate * seconds))
        return target + (start - target) * decay

    def gate(self, samples: np.ndarray, input_db: float, profile: Profile):
        if profile.mute:
            self.gate_gain = 0.0
            self.gate_hold = 0
            samples.fill(0)
            return samples
        threshold = profile.gate_db - (6 if self.gate_hold > 0 else 0)
        if input_db >= threshold:
            self.gate_hold = int(self.rate * 0.15)
            envelope = self._envelope(self.gate_gain, 1.0, len(samples), 0.004)
        else:
            # Consume the hold in samples, including a partial inference block.
            # A 171 ms block must not erase the entire 150 ms hold immediately.
            held = min(self.gate_hold, len(samples))
            self.gate_hold -= held
            prefix = self._envelope(self.gate_gain, 1.0, held, 0.004)
            start = float(prefix[-1]) if held else self.gate_gain
            release = self._envelope(start, 0.0, len(samples) - held, 0.08)
            envelope = np.concatenate((prefix, release))
        self.gate_gain = float(envelope[-1])
        samples *= envelope
        return samples

    def level_voice(self, samples: np.ndarray, input_db: float, profile: Profile):
        if not profile.voice_leveling:
            self.voice_gain = 1.0
            return samples
        rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
        # Freeze the envelope at ambient levels rather than increasing gain
        # through pauses. This is a level detector, not a speech classifier.
        if input_db >= max(-45, profile.gate_db + 12) and rms > 1e-4:
            target_db = min(-18.0, max(-26.0, input_db))
            correction_db = np.clip(target_db - 20 * math.log10(rms), -12, 24)
            target = 10 ** (float(correction_db) / 20)
            seconds = 0.02 if target < self.voice_gain else 0.18
            envelope = self._envelope(self.voice_gain, target, len(samples), seconds)
            self.voice_gain = float(envelope[-1])
            samples = samples * envelope
        else:
            samples = samples * self.voice_gain
        return samples

    @property
    def voice_gain_db(self):
        return 20 * math.log10(max(self.voice_gain, 1e-6))
