import json
import platform
import shutil
import subprocess

import numpy as np
import onnxruntime as ort
import psutil
from onnx import TensorProto, helper

from .audio import devices
from .config import data_directory


def windows_gpu() -> dict:
    if platform.system() != "Windows":
        return {"adapters": [], "directx12": None, "reason": "Détection Windows indisponible sur cet hôte."}
    command = (
        "Get-CimInstance Win32_VideoController | "
        "Select-Object Name,DriverVersion,PNPDeviceID,Status | ConvertTo-Json -Compress"
    )
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        data = json.loads(result.stdout.lstrip("\ufeff"))
        return {
            "adapters": data if isinstance(data, list) else [data],
            "directx12": None,
            "reason": "Nom/pilote WMI. Mémoire dédiée et DirectX fournis séparément par DXGI natif.",
        }
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        return {"adapters": [], "directx12": None, "reason": str(exc)}


def onnx_probe(provider: str, gpu_id: int = 0) -> dict:
    """Actually execute one ONNX operation; this is not an RVC compatibility benchmark."""
    available = ort.get_available_providers()
    if provider not in available:
        raise ValueError(f"Fournisseur absent : {provider}. Disponibles : {available}")
    graph = helper.make_graph(
        [helper.make_node("Add", ["x", "y"], ["z"])],
        "backend-probe",
        [
            helper.make_tensor_value_info("x", TensorProto.FLOAT, [1, 4]),
            helper.make_tensor_value_info("y", TensorProto.FLOAT, [1, 4]),
        ],
        [helper.make_tensor_value_info("z", TensorProto.FLOAT, [1, 4])],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 9
    options = ort.SessionOptions()
    options.enable_mem_pattern = False
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    options.intra_op_num_threads = 2
    if provider != "CPUExecutionProvider":
        options.add_session_config_entry("session.disable_cpu_ep_fallback", "1")
    providers = [(provider, {"device_id": gpu_id})] if provider == "DmlExecutionProvider" else [provider]
    session = ort.InferenceSession(model.SerializeToString(), options, providers=providers)
    session.disable_fallback()
    actual = session.get_providers()
    if actual[0] != provider:
        raise RuntimeError("ONNX Runtime a changé de fournisseur pendant l'initialisation.")
    x = np.arange(4, dtype=np.float32).reshape(1, 4)
    output = session.run(["z"], {"x": x, "y": x})[0]
    if not np.array_equal(output, x * 2):
        raise RuntimeError("Résultat du test ONNX incorrect.")
    return {
        "passed": True,
        "requested": provider,
        "session_providers": actual,
        "scope": "Une opération Add exécutée avec le fournisseur demandé. Le modèle RVC reste à vérifier.",
    }


def report() -> dict:
    try:
        audio = devices()
        audio_error = None
    except Exception as exc:
        audio, audio_error = [], str(exc)
    disk = shutil.disk_usage(data_directory().parent if data_directory().parent.exists() else ".")
    return {
        "system": platform.system(),
        "release": platform.release(),
        "python": platform.python_version(),
        "onnxruntime": ort.__version__,
        "available_providers": ort.get_available_providers(),
        "gpu": windows_gpu(),
        "devices": audio,
        "audio_error": audio_error,
        "free_disk_bytes": disk.free,
        "ram_bytes": psutil.virtual_memory().total,
        "data_directory": str(data_directory()),
        "ffmpeg_available": shutil.which("ffmpeg") is not None,
        "virtual_cable_found": any(device["virtual_cable"] for device in audio),
        "training_backend": None,
        "gpu_usage_percent": None,
        "gpu_vram_used_bytes": None,
        "privacy": "Traitement local, aucun téléchargement automatique, aucune télémétrie.",
    }


def main():
    print(json.dumps(report(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
