from pathlib import Path

import pytest

from colab_agent.config import init_config, load_config


def test_layers(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    init_config().write_text('[server]\nmodel="a"\nport=3000')
    (workspace / ".colab-agent.toml").write_text('[server]\nmodel="b"')
    assert load_config(workspace).server.model == "b"
    monkeypatch.setenv("COLAB_AGENT_SERVER_MODEL", "c")
    monkeypatch.setenv("COLAB_AGENT_NO_COLAB", "true")
    assert load_config(workspace).server.model == "c"
    cfg = load_config(workspace, model="d", mode="auto-edits")
    assert cfg.server.model == "d" and cfg.server.port == 3000 and not cfg.managed
    assert cfg.agent.approval_mode == "auto-edits"


def test_invalid(workspace: Path) -> None:
    with pytest.raises(ValueError):
        load_config(workspace, mode="unsafe")
    with pytest.raises(ValueError):
        load_config(workspace, endpoint="file:///tmp")


def test_gpu_auto_and_fallback(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLAB_AGENT_COLAB_FALLBACK_GPUS", "a100, l4, t4")
    cfg = load_config(workspace, gpu="auto")
    assert cfg.colab.gpu == "AUTO"
    assert cfg.colab.fallback_gpus == ["A100", "L4", "T4"]


def test_separate_user_homes(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    first = init_config()
    key = load_config(workspace).server.tunnel_key
    assert len(key) >= 32
    assert load_config(workspace).storage.db_path.expanduser().parent == first.parent
    for var in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(var, str(workspace.parent / "another-user"))
    assert not load_config(workspace).server.tunnel_key
    second = init_config()
    cfg = load_config(workspace)
    assert second.parent != first.parent
    assert cfg.storage.db_path.expanduser().parent == second.parent
    assert cfg.server.tunnel_key and cfg.server.tunnel_key != key
    assert not cfg.endpoint and cfg.colab.colab_cli_path == "colab"
