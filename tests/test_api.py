import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from voxforge.api import create_app

TOKEN = "test-session-" + "a" * 32
HEADERS = {"X-Voxforge-Token": TOKEN}


def test_audio_driver_failure_returns_actionable_error(client, monkeypatch):
    import sounddevice as sd

    def fail_start(self, profile):
        raise sd.PortAudioError("WdmSyncIoctl: DeviceIoControl", -9999)

    monkeypatch.setattr("voxforge.audio.AudioController.start", fail_start)
    profile = client.get("/api/profile", headers=HEADERS).json()
    response = client.post("/api/audio/start", json=profile, headers=HEADERS)
    assert response.status_code == 503
    assert "Windows WASAPI" in response.json()["detail"]
    assert "WdmSyncIoctl" in response.json()["detail"]


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "api-data", token=TOKEN)) as value:
        yield value


def test_local_service_requires_session_and_rejects_cross_origin(client):
    assert client.get("/api/health").status_code == 401
    assert client.get("/api/health", headers=HEADERS).json()["ok"] is True
    assert client.get("/api/health", headers={**HEADERS, "Origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/health", headers={**HEADERS, "Host": "evil.example"}).status_code == 403


def test_model_import_export_and_delete_real_files(client, schema_graph):
    value = {
        "path": str(schema_graph),
        "name": "Contrat seulement",
        "provenance": "Test non vocal",
        "authorized": True,
    }
    response = client.post("/api/models/import", json=value, headers=HEADERS)
    assert response.status_code == 200, response.text
    model = response.json()
    archive = client.get(f"/api/models/{model['id']}/export", headers=HEADERS)
    assert archive.status_code == 200
    with zipfile.ZipFile(io.BytesIO(archive.content)) as content:
        assert content.read("voice.onnx") == schema_graph.read_bytes()
        assert "provenance.json" in content.namelist()
    assert client.delete(f"/api/models/{model['id']}", headers=HEADERS).status_code == 200
    assert client.get("/api/models", headers=HEADERS).json() == []
    assert schema_graph.is_file()


def test_profile_import_clamps_invalid_values_and_does_not_overwrite(client):
    profile = client.get("/api/profile", headers=HEADERS).json()
    profile["pitch"] = 9
    assert client.put("/api/profile", headers=HEADERS, json=profile).status_code == 200
    profile["pitch"] = 90
    assert client.put("/api/profile", headers=HEADERS, json=profile).status_code == 422
    assert client.get("/api/profile", headers=HEADERS).json()["pitch"] == 9


def test_cpu_backend_probe_really_executes_onnx(client):
    result = client.post("/api/diagnostics/onnx", headers=HEADERS, json={"provider": "CPUExecutionProvider"})
    assert result.status_code == 200, result.text
    assert result.json()["passed"] is True
    assert result.json()["session_providers"][0] == "CPUExecutionProvider"
    assert "Add" in result.json()["scope"]


def test_missing_directml_is_an_error_not_a_fake_gpu_success(client):
    import onnxruntime as ort

    if "DmlExecutionProvider" in ort.get_available_providers():
        pytest.skip("Host actually has DirectML; covered by hardware procedure")
    result = client.post("/api/diagnostics/onnx", headers=HEADERS, json={"provider": "DmlExecutionProvider"})
    assert result.status_code == 400
    assert "absent" in result.json()["detail"]


def test_no_audio_metrics_are_invented(client):
    result = client.get("/api/status", headers=HEADERS).json()
    assert result["running"] is False
    assert result["gpu_usage_percent"] is None
    assert result["total_loopback_ms"] is None
    assert result["waveform"] == []


def test_missing_engine_returns_a_concrete_unavailability_error(client):
    import socket

    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
    profile = client.get("/api/profile", headers=HEADERS).json()
    profile["engine_url"] = f"http://127.0.0.1:{port}"
    result = client.post("/api/engine/probe", headers=HEADERS, json=profile)
    assert result.status_code == 503
    assert "Moteur local inaccessible" in result.json()["detail"]
