from pathlib import Path

from ..config import Config, Server
from ..constants import MARKER
from .scripts import bootstrap_custom, bootstrap_llamacpp, bootstrap_ollama
from .tunnel import COMMON, URL_PATTERN, tunnel_script


def health_path(server: Server) -> str:
    return {"ollama": "/api/tags", "llamacpp": "/v1/models", "custom": server.custom_health_path}[
        server.profile
    ]


def bootstrap(cfg: Config) -> str:
    server = cfg.server
    data = server.model_dump(exclude={"tunnel_key"})
    data["api_key"] = cfg.bearer
    if server.profile == "custom":
        if server.custom_script:
            path = Path(server.custom_script).expanduser()
            data["custom_script"] = path.read_text(encoding="utf-8")
            data["suffix"] = ".py" if path.suffix == ".py" else ".sh"
        elif not server.custom_command:
            raise ValueError("Set server.custom_script or server.custom_command")
    if server.profile == "llamacpp" and not server.model.startswith(("/", "https://")):
        raise ValueError("llamacpp requires a direct HTTPS GGUF URL or an absolute VM path")
    data.update(health=health_path(server), timeout=cfg.colab.health_timeout_s)
    body = {
        "ollama": bootstrap_ollama.SCRIPT,
        "llamacpp": bootstrap_llamacpp.SCRIPT,
        "custom": bootstrap_custom.SCRIPT,
    }[server.profile]
    source = (
        f"cfg={data!r}\nmarker={MARKER!r}\nurl_pattern={URL_PATTERN!r}\n"
        + COMMON
        + body
        + tunnel_script()
    )
    # Isolate imports and variables from the user's persistent notebook kernel.
    return f"exec({source!r}, {{}})"
