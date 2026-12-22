import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def data_directory() -> Path:
    override = os.environ.get("VOXFORGE_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    base = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share"))
    return base / "VOXFORGE AI"


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    input_device: int | None = Field(default=None, ge=0)
    output_device: int | None = Field(default=None, ge=0)
    monitor_device: int | None = Field(default=None, ge=0)
    input_identity: str | None = None
    output_identity: str | None = None
    monitor_identity: str | None = None
    sample_rate: Literal[24000, 48000] = 48000
    block_frames: int = Field(default=4096, ge=256, le=8192)
    queue_blocks: int = Field(default=2, ge=1, le=4)
    playback_buffer_blocks: int = Field(default=2, ge=1, le=3)
    input_gain_db: float = Field(default=0, ge=-30, le=18)
    output_gain_db: float = Field(default=0, ge=-30, le=12)
    gate_db: float = Field(default=-60, ge=-90, le=-20)
    voice_leveling: bool = True
    mute: bool = False
    monitoring: bool = False
    conversion: bool = True
    model_id: str | None = None
    engine_url: str = "http://127.0.0.1:18888"
    transport: Literal["socketio", "http"] = "socketio"
    gpu_id: int = Field(default=0, ge=-1, le=15)
    require_directml: bool = False
    pitch: int = Field(default=0, ge=-24, le=24)
    index_rate: float = Field(default=0, ge=0, le=1)
    protect: float = Field(default=0.5, ge=0, le=0.5)
    context_frames: int = Field(default=4096, ge=1024, le=65536)
    f0: Literal["rmvpe_onnx", "harvest", "dio"] = "rmvpe_onnx"

    @field_validator("engine_url")
    @classmethod
    def local_engine_only(cls, value: str) -> str:
        url = urlsplit(value)
        if (
            url.scheme != "http"
            or url.hostname not in {"127.0.0.1", "localhost", "::1"}
            or url.username
            or url.password
            or url.query
            or url.fragment
            or url.path not in {"", "/"}
        ):
            raise ValueError("Le moteur doit utiliser une URL HTTP locale, sans chemin ni identifiants.")
        _ = url.port  # validate numeric port
        return value.rstrip("/")

    @model_validator(mode="after")
    def prevent_feedback(self):
        if self.monitoring and self.monitor_device is None:
            raise ValueError("Choisissez une sortie de monitoring.")
        if self.monitoring and self.monitor_device == self.output_device:
            raise ValueError("Le monitoring doit utiliser une sortie distincte.")
        return self
