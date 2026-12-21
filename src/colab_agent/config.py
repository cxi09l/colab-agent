from __future__ import annotations

import os
import secrets
import tomllib
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import tomli_w
from pydantic import BaseModel, ConfigDict, Field, PositiveInt, field_validator

from .constants import ENV, HOME, NAME

Mode = Literal["ask", "auto-edits", "yolo"]
Profile = Literal["ollama", "llamacpp", "custom"]
HardwareGpu = Literal["CPU", "T4", "L4", "A100", "H100", "G4"]
GpuChoice = Literal["AUTO", "CPU", "T4", "L4", "A100", "H100", "G4"]


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, hide_input_in_errors=True)


class Colab(Settings):
    adapter: Literal["colab-cli"] = "colab-cli"
    gpu: GpuChoice = "T4"
    fallback_gpus: list[HardwareGpu] = Field(default_factory=list)
    keep_alive_on_exit: bool = True
    health_timeout_s: PositiveInt = 180
    wsl_distro: str = ""
    colab_cli_path: str = Field(default="colab", min_length=1)

    @field_validator("gpu", mode="before")
    @classmethod
    def normalize_gpu(cls, value: Any) -> Any:
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("fallback_gpus", mode="before")
    @classmethod
    def normalize_fallback_gpus(cls, value: Any) -> Any:
        if isinstance(value, str):
            return [item.strip().upper() for item in value.split(",") if item.strip()]
        if isinstance(value, list):
            return [item.strip().upper() if isinstance(item, str) else item for item in value]
        return value


class Server(Settings):
    profile: Profile = "ollama"
    model: str = Field(default="qwen2.5-coder:7b", min_length=1)
    port: int = Field(default=11434, ge=1, le=65535)
    context_window: PositiveInt = 32768
    custom_script: str = ""
    custom_command: str = ""
    custom_health_path: str = Field(default="/health", pattern="^/[^/]")
    api_key: str = Field(default="colab-local", repr=False)
    tunnel_key: str = Field(default="", repr=False)
    tunnel: Literal["trycloudflare"] = "trycloudflare"


class Agent(Settings):
    approval_mode: Mode = "ask"
    max_steps: PositiveInt = 25
    max_output_chars: PositiveInt = 16000
    shell_timeout_s: PositiveInt = 60
    colab_exec_timeout_s: PositiveInt = 180
    temperature: float = Field(default=0.2, ge=0, le=2)
    compact_threshold: float = Field(default=0.8, gt=0, le=1)


class Storage(Settings):
    db_path: Path = Path(HOME) / "state.db"
    export_dir: Path = Path(HOME) / "exports"


class Config(Settings):
    colab: Colab = Colab()
    server: Server = Server()
    agent: Agent = Agent()
    storage: Storage = Storage()
    endpoint: str = ""
    no_colab: bool = False
    resume: str = ""
    continue_session: bool = False
    prompt: str = ""

    @field_validator("endpoint")
    @classmethod
    def validate_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if value and (
            parts.scheme not in ("http", "https")
            or not parts.hostname
            or parts.username
            or parts.query
            or parts.fragment
        ):
            raise ValueError("Use an http(s) base URL without credentials or query parameters")
        return value.rstrip("/")

    @property
    def managed(self) -> bool:
        return not (self.no_colab or self.endpoint)

    @property
    def bearer(self) -> str:
        if self.managed and self.server.profile == "ollama" and self.server.tunnel_key:
            return self.server.tunnel_key
        return self.server.api_key


def global_path() -> Path:
    return Path(HOME).expanduser() / "config.toml"


def init_config() -> Path:
    path = global_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    config = Config()
    config.server.tunnel_key = secrets.token_urlsafe(32)
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as file:
        tomli_w.dump(
            config.model_dump(mode="json", exclude={"prompt", "resume", "continue_session"}), file
        )
    return path


def load_config(workspace: Path | None, **flags: Any) -> Config:
    data = Config().model_dump()
    paths = [global_path()]
    if workspace is not None:
        paths.append(workspace / f".{NAME}.toml")
    for path in paths:
        if path.is_file():
            with path.open("rb") as file:
                values = tomllib.load(file)
            for key, value in values.items():
                if isinstance(data.get(key), dict):
                    if not isinstance(value, dict):
                        raise TypeError(f"{path}: expected a [{key}] table")
                    data[key].update(value)
                else:
                    data[key] = value
    aliases = {"approval_mode": "mode", "continue_session": "continue"}
    for section, fields in list(data.items()):
        group = fields if isinstance(fields, dict) else data
        for key in list(fields) if isinstance(fields, dict) else [section]:
            alias = aliases.get(key, key)
            names = [alias, key]
            if group is not data:
                names.append(f"{section}_{key}")
            for name in names:
                if ENV + name.upper() in os.environ:
                    group[key] = os.environ[ENV + name.upper()]
            if flags.get(alias) is not None:
                group[key] = flags[alias]
    return Config.model_validate(data)
