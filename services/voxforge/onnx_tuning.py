"""Cache weight-identical ONNX graphs with bounded CPU session thread pools."""

import json
from pathlib import Path

import onnx

from .storage import sha256


def realtime_contentvec(source: Path, cache: Path) -> Path:
    if not source.is_file():
        return source
    digest = sha256(source)
    destination = cache / f"contentvec-{digest}-threads2-v1.onnx"
    if destination.is_file():
        return destination
    cache.mkdir(parents=True, exist_ok=True)
    model = onnx.load(source)
    properties = {item.key: item.value for item in model.metadata_props}
    properties["ort_config"] = json.dumps({"session_options": {
        "intra_op_num_threads": 2, "inter_op_num_threads": 1,
        "execution_mode": 0, "graph_optimization_level": 99,
    }})
    onnx.helper.set_model_props(model, properties)
    temporary = destination.with_suffix(".tmp")
    try:
        onnx.save_model(model, temporary)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination
