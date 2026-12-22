import pytest
from fastapi.testclient import TestClient

from voxforge.api import create_app
from voxforge.runtime import EngineRuntime


def test_existing_engine_is_reused_and_never_terminated(tmp_path, monkeypatch):
    runtime = EngineRuntime(tmp_path)
    monkeypatch.setattr(runtime, "_probe", lambda client: True)
    runtime.ensure("http://127.0.0.1:18888")
    assert runtime.status() == {"state": "Prêt", "error": None, "managed": False}
    runtime.close()
    assert runtime.child is None


def test_missing_engine_and_cancellation_are_actionable(tmp_path, monkeypatch):
    runtime = EngineRuntime(tmp_path)
    runtime.directory = None
    monkeypatch.setattr(runtime, "_probe", lambda client: False)
    with pytest.raises(RuntimeError, match="Moteur intégré absent"):
        runtime.ensure("http://127.0.0.1:18888")
    runtime.close()
    with pytest.raises(RuntimeError, match="se ferme"):
        runtime.ensure("http://127.0.0.1:18888")


def test_engine_is_started_on_app_open_and_stopped_on_shutdown(tmp_path, monkeypatch):
    events = []

    class Runtime:
        def __init__(self, root):
            pass

        def start_background(self, url):
            events.append("start")

        def status(self):
            return {"state": "Prêt", "error": None, "managed": True}

        def close(self):
            events.append("close")

    monkeypatch.setattr("voxforge.api.EngineRuntime", Runtime)
    with TestClient(create_app(tmp_path, "a" * 32, managed_engine=True)) as client:
        assert events == ["start"]
        headers = {"X-Voxforge-Token": "a" * 32}
        assert client.get("/api/status", headers=headers).json()["engine_runtime"]["managed"]
        assert client.post("/api/shutdown").status_code == 401
        assert client.post("/api/shutdown", headers=headers).status_code == 200
        assert events == ["start", "close"]
    assert events[-1] == "close"
