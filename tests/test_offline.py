"""Audio file/adapter integration with a test double, not a real voice model."""

import numpy as np
import pytest
import soundfile as sf
from voxforge.config import Profile
from voxforge.offline import convert_file


def test_file_conversion_resamples_writes_wav_and_preserves_original(store, tmp_path, monkeypatch):
    source = tmp_path / "authorized-test.wav"
    signal = np.sin(np.arange(1200) * 0.1).astype(np.float32) * 0.1
    sf.write(source, signal, 24000)
    before = source.read_bytes()
    destination = tmp_path / "converted.wav"

    class TransportDouble:
        closed = False
        sizes = []

        def __init__(self, profile, store):
            pass

        def prepare(self):
            return {"backend": "test-double", "providers": []}

        def convert(self, pcm):
            TransportDouble.sizes.append(len(pcm))
            return (pcm // 2, {"engine_roundtrip_ms": 1.5})

        def close(self):
            TransportDouble.closed = True

    monkeypatch.setattr("voxforge.offline.WOkadaEngine", TransportDouble)
    monkeypatch.setattr(store, "update_model", lambda *args, **kwargs: None)
    result = convert_file(source, destination, Profile(model_id="fixture", block_frames=512), store)
    output, rate = sf.read(destination)
    assert rate == 48000
    assert len(output) == 2400
    assert np.any(output)
    assert result["mean_roundtrip_ms"] == 1.5
    assert result["quality_verified"] is False
    assert source.read_bytes() == before
    assert TransportDouble.closed
    assert set(TransportDouble.sizes) == {512}  # Match warmup and speech sizes.


def test_file_conversion_rejects_destructive_target_and_no_signal(store, tmp_path):
    source = tmp_path / "silence.wav"
    sf.write(source, np.zeros(1000), 48000)
    with pytest.raises(ValueError, match="distincte"):
        convert_file(source, source, Profile(), store)
    with pytest.raises(ValueError, match="signal"):
        convert_file(source, tmp_path / "out.wav", Profile(), store)
