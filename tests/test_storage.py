import json

import onnx
import pytest
from pydantic import ValidationError
from voxforge.config import Profile
from voxforge.storage import Store, validate_onnx


def test_profiles_survive_restart(tmp_path):
    first = Store(tmp_path / "data")
    expected = Profile(input_device=7, output_device=9, pitch=-7, gpu_id=-1)
    first.save_profile(expected)
    first.save_profile(expected, "Jeu / test")
    first.close()
    second = Store(tmp_path / "data")
    assert second.profile() == expected
    assert second.profiles() == ["Jeu / test", "default"]
    second.close()


@pytest.mark.parametrize(
    "values",
    [
        {"pitch": 25},
        {"block_frames": 0},
        {"input_gain_db": float("nan")},
        {"engine_url": "https://example.com"},
        {"engine_url": "http://localhost.evil/"},
        {"engine_url": "http://user:pass@localhost"},
        {"engine_url": "http://127.0.0.1/x"},
        {"engine_url": "http://127.0.0.1:abc"},
        {"sample_rate": 44100},
        {"monitoring": True, "monitor_device": 2, "output_device": 2},
        {"monitoring": True},
        {"fake_cpu": 42},
    ],
)
def test_profile_rejects_invalid_controls(values):
    with pytest.raises(ValidationError):
        Profile(**values)


def test_import_export_integrity_and_provenance(store, schema_graph):
    model = store.import_model(
        schema_graph, "Test de contrat", "Fixture non vocale", True, category="Parodie"
    )
    assert schema_graph.is_file()
    assert model["synthetic_label"] == "Voix synthétique / parodie"
    assert model["validation"] == "structure_validée"
    assert store.model_path(model).read_bytes() == schema_graph.read_bytes()
    store.update_model(model["id"], name="Renommé", favorite=True)
    assert store.models()[0]["favorite"] is True
    assert store.model(model["id"])["name"] == "Renommé"
    store.model_path(model).write_bytes(b"corrupted")
    with pytest.raises(ValueError, match="intégrité"):
        store.model_path(model)
    store.delete_model(model["id"])
    assert store.models() == []
    assert schema_graph.is_file()


def test_model_rejects_missing_rights(store, schema_graph):
    with pytest.raises(ValueError, match="autorisation"):
        store.import_model(schema_graph, "x", "", False)
    assert store.models() == []


def test_model_rejects_false_metadata(schema_graph):
    model = onnx.load(schema_graph)
    model.metadata_props[0].value = json.dumps({"embChannels": 128, "samplingRate": 1234})
    onnx.save(model, schema_graph)
    with pytest.raises(ValueError, match="Métadonnées"):
        validate_onnx(schema_graph)


def test_untrusted_pickle_is_never_loaded(store, tmp_path):
    path = tmp_path / "untrusted.pth"
    path.write_bytes(b"not a torch model")
    with pytest.raises(ValueError, match="confiance"):
        store.import_model(path, "x", "inconnue", True)
    assert store.models() == []


def test_corrupt_onnx_leaves_no_orphan_files(store, tmp_path):
    path = tmp_path / "bad.onnx"
    path.write_bytes(b"not onnx")
    with pytest.raises(Exception):
        store.import_model(path, "x", "fixture", True)
    assert store.models() == []
    assert list((store.root / "models").iterdir()) == []


def test_optimized_copy_requires_same_source_and_intact_export(store, schema_graph, tmp_path):
    source = tmp_path / 'trusted-source.pth'
    source.write_bytes(b'checkpoint fixture, never unpickled by this test')
    model = store.import_model(source, 'Checkpoint', 'Fixture', True, trusted_pth=True)
    assert store.optimized_path(model) is None
    cached = store.cache_onnx(model, schema_graph)
    model = store.model(model['id'])
    assert store.optimized_path(model) == cached
    assert store.model_path(model).read_bytes() == source.read_bytes()
    assert model['format'] == 'pth'
    assert store.optimized_path({**model, 'sha256': 'changed'}) is None
    cached.write_bytes(b'corrupt export')
    assert store.optimized_path(model) is None
