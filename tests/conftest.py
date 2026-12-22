from pathlib import Path

import numpy as np
import onnx
import pytest
from onnx import TensorProto, helper
from voxforge.storage import Store


@pytest.fixture
def store(tmp_path):
    value = Store(tmp_path / "data")
    yield value
    value.close()


@pytest.fixture
def schema_graph(tmp_path) -> Path:
    """A contract-only ONNX fixture. This is deliberately NOT a voice conversion model."""
    import json

    inputs = [
        helper.make_tensor_value_info("feats", TensorProto.FLOAT, [1, "n", 256]),
        helper.make_tensor_value_info("p_len", TensorProto.INT64, [1]),
        helper.make_tensor_value_info("pitch", TensorProto.INT64, [1, "n"]),
        helper.make_tensor_value_info("pitchf", TensorProto.FLOAT, [1, "n"]),
        helper.make_tensor_value_info("sid", TensorProto.INT64, [1]),
    ]
    graph = helper.make_graph(
        [helper.make_node("Identity", ["feats"], ["audio"])],
        "schema-only",
        inputs,
        [helper.make_tensor_value_info("audio", TensorProto.FLOAT, [1, "n", 256])],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 9
    entry = model.metadata_props.add()
    entry.key = "metadata"
    entry.value = json.dumps({"embChannels": 256, "samplingRate": 40000, "f0": True, "version": "2.1"})
    path = tmp_path / "schema-only.onnx"
    onnx.save(model, path)
    return path


@pytest.fixture
def pcm():
    return np.arange(-1024, 1024, dtype=np.int16)
