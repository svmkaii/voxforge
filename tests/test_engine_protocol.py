"""Wire tests against unmodified upstream handlers with a deterministic test double.

These verify transport interoperability, not RVC inference or voice quality.
"""

import importlib.util
import json
import socket
import sys
import threading
import time
import types
from pathlib import Path

import httpx
import numpy as np
import pytest
import socketio
import uvicorn
from fastapi import FastAPI
from voxforge.config import Profile
from voxforge.engine import EngineError, WOkadaEngine, inspect_pipeline


class ProtocolOracle:
    def setEmitTo(self, callback):
        self.callback = callback

    def changeVoice(self, data):
        return (np.clip(data.astype(np.int32) * 2, -32768, 32767).astype(np.int16), [0.001, 0.002, 0.003])


@pytest.fixture
def official_peer(monkeypatch):
    stub = types.ModuleType("voice_changer.VoiceChangerManager")
    stub.VoiceChangerManager = ProtocolOracle
    monkeypatch.setitem(sys.modules, "voice_changer", types.ModuleType("voice_changer"))
    monkeypatch.setitem(sys.modules, "voice_changer.VoiceChangerManager", stub)
    modules = []
    for name in ("wokada_namespace", "wokada_rest"):
        spec = importlib.util.spec_from_file_location(name, Path(__file__).parent / "vendor" / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        modules.append(module)
    manager = ProtocolOracle()
    rest = FastAPI()
    rest.include_router(modules[1].MMVC_Rest_VoiceChanger(manager).router)
    sio = socketio.AsyncServer(async_mode="asgi")
    sio.register_namespace(modules[0].MMVC_Namespace("/test", manager))
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    listener.listen()
    app = socketio.ASGIApp(sio, other_asgi_app=rest)
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 5
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.01)
    assert server.started
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)
    assert not thread.is_alive()


def test_binary_pcm_matches_official_socketio_handler(official_peer, pcm):
    engine = WOkadaEngine(Profile(engine_url=official_peer))
    try:
        engine._connect_socket()
        for _ in range(3):
            output, metrics = engine.convert(pcm)
            np.testing.assert_array_equal(output, pcm * 2)
            assert metrics["engine_main_ms"] == 2
            assert metrics["engine_roundtrip_ms"] > 0
    finally:
        engine.close()


def test_pcm_matches_official_rest_handler(official_peer, pcm):
    engine = WOkadaEngine(Profile(engine_url=official_peer, transport="http"))
    try:
        output, metrics = engine.convert(pcm)
        np.testing.assert_array_equal(output, pcm * 2)
        assert metrics["engine_roundtrip_ms"] > 0
        assert "engine_main_ms" not in metrics  # REST does not report this metric
    finally:
        engine.close()


def test_provider_report_is_not_inferred_from_gpu_selection():
    info = {
        "gpu": 0,
        "pipelineInfo": {"inferencer": {"gpu": 0, "onnxExecutionProvider": ["CPUExecutionProvider"]}},
    }
    assert inspect_pipeline(info)["backend"] == "CPUExecutionProvider"
    assert inspect_pipeline({"gpu": 0, "pipelineInfo": "None"})["initialized"] is False


def test_model_loading_does_not_overwrite_external_slot_and_enforces_directml(store, schema_graph):
    model = store.import_model(schema_graph, "Schema fixture", "No voice model", True)
    profile = Profile(model_id=model["id"], require_directml=True, transport="http")
    engine = WOkadaEngine(profile, store)
    info = {
        "status": "OK",
        "modelSlots": [
            {"slotIndex": 0, "modelFile": "external-user-model.pth", "voiceChangerType": "RVC"},
            {"slotIndex": 1, "modelFile": ""},
        ],
        "pipelineInfo": {"inferencer": {"onnxExecutionProvider": ["CPUExecutionProvider"]}},
    }
    loaded = []

    def respond(request):
        from urllib.parse import parse_qs

        data = (
            parse_qs(request.content.decode())
            if request.url.path in {"/load_model", "/update_settings"}
            else {}
        )
        if request.url.path == "/upload_file":
            return httpx.Response(200, json={"status": "OK"})
        if request.url.path == "/load_model":
            params = json.loads(data["params"][0])
            loaded.append(params)
            info["modelSlots"][1] = {
                "slotIndex": 1,
                "modelFile": params["files"][0]["name"],
                "voiceChangerType": "RVC",
            }
            return httpx.Response(200, json=None)
        if request.url.path == "/update_settings":
            val = data["val"][0]
            info[data["key"][0]] = {"false": False, "true": True}.get(val, val)
        return httpx.Response(200, json=info)

    engine.http.close()
    engine.http = httpx.Client(base_url=profile.engine_url, transport=httpx.MockTransport(respond))
    try:
        with pytest.raises(EngineError, match="DirectML"):
            engine.prepare()
        assert loaded[0]["slot"] == 1
        assert info["modelSlots"][0]["modelFile"] == "external-user-model.pth"
        assert info["passThrough"] is False
    finally:
        engine.close()


def test_ignored_engine_setting_and_empty_audio_are_errors(pcm):
    engine = WOkadaEngine(Profile(transport="http"))
    engine.http.close()
    engine.http = httpx.Client(
        base_url=engine.profile.engine_url,
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"status": "OK"})),
    )
    try:
        with pytest.raises(EngineError, match="appliqué"):
            engine.setting("gpu", 0)
    finally:
        engine.close()


def test_pth_is_exported_on_cpu_then_loaded_with_directml_and_cached(store, schema_graph, tmp_path, monkeypatch):
    source = tmp_path / 'trusted.pth'
    source.write_bytes(b'checkpoint fixture')
    model = store.import_model(source, 'Checkpoint', 'Fixture', True, trusted_pth=True)
    engine = WOkadaEngine(Profile(model_id=model['id'], require_directml=True, transport='http'), store)
    loads, requests = [], []
    monkeypatch.setattr(engine, 'probe', lambda: {})

    def prepare(selected, path, index, **options):
        loads.append((selected['format'], options))
        return {'backend': 'DmlExecutionProvider', 'providers': ['DmlExecutionProvider']}

    def respond(request):
        requests.append(request.url.path)
        if request.url.path == '/onnx':
            return httpx.Response(200, json={'status': 'ok', 'path': '/tmp/export.onnx'})
        return httpx.Response(200, content=schema_graph.read_bytes())

    monkeypatch.setattr(engine, '_prepare_model', prepare)
    engine.http.close()
    engine.http = httpx.Client(base_url=engine.profile.engine_url, transport=httpx.MockTransport(respond))
    try:
        report = engine.prepare()
        assert loads == [('pth', {'require_directml': False, 'gpu_id': -1}), ('onnx', {})]
        assert requests == ['/onnx', '/tmp/export.onnx']
        assert report['optimized'] and report['source_format'] == 'pth'
        assert report['execution_format'] == 'onnx'
        loads.clear()
        requests.clear()
        engine.prepare()
        assert loads == [('onnx', {})]
        assert requests == []
    finally:
        engine.close()


@pytest.mark.parametrize('path', ['https://example.com/export.onnx', '//example.com/tmp/x', '/tmp/../secret', '/other/export.onnx'])
def test_export_refuses_nonlocal_download_paths(path, store):
    engine = WOkadaEngine(Profile(), store)
    engine.http.close()
    engine.http = httpx.Client(base_url=engine.profile.engine_url, transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={'status': 'ok', 'path': path})))
    try:
        with pytest.raises(EngineError, match='local valide'):
            engine._export_onnx({})
    finally:
        engine.close()
