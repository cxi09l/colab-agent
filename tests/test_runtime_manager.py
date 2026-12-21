import ast
import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from conftest import FakeColab, MockLLM

from colab_agent.config import Config
from colab_agent.runtime import colab_cli
from colab_agent.runtime.base import ExecResult
from colab_agent.runtime.colab_cli import ColabCLI, decode, parse_sessions
from colab_agent.runtime.manager import RuntimeManager
from colab_agent.runtime.profiles import bootstrap
from colab_agent.runtime.scripts.bootstrap_ollama import GATEWAY
from colab_agent.storage.repository import Repository


async def test_default_tunnel_refused(repo: Repository, adapter: FakeColab) -> None:
    with pytest.raises(ValueError, match="tunnel_key"):
        await RuntimeManager(Config(), repo, adapter).ensure_ready()
    assert adapter.created == 0


async def test_account_switch(
    repo: Repository, adapter: FakeColab, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = Config()
    cfg.server.tunnel_key = "offline-test"
    manager = RuntimeManager(cfg, repo, adapter)
    health = AsyncMock(return_value=4)
    monkeypatch.setattr(manager, "healthcheck", health)
    original = await manager.ensure_ready()
    health.reset_mock()
    monkeypatch.setattr(adapter, "list_runtimes", AsyncMock(return_value=[]))
    with pytest.raises(RuntimeError, match="current Colab account"):
        await manager.verify_session(original.remote_id)
    assert not manager.state
    with pytest.raises(RuntimeError, match="current Colab account"):
        await manager.stop()
    new = await manager.ensure_ready()
    assert new.remote_id != original.remote_id
    health.assert_awaited_once_with(new.url)
    assert not adapter.stopped


async def test_lifecycle(
    repo: Repository, adapter: FakeColab, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = Config()
    cfg.server.tunnel_key = "offline-test"
    manager = RuntimeManager(cfg, repo, adapter)
    monkeypatch.setattr(manager, "healthcheck", AsyncMock(side_effect=[12, 10, None, 3]))
    assert (await manager.ensure_ready()).latency_ms == 12
    assert (await manager.ensure_ready()).latency_ms == 10
    assert adapter.created == 1
    assert (await manager.ensure_healthy_or_reconnect()).remote_id == "2"
    assert adapter.stopped == ["1"]
    await manager.stop()
    assert not repo.runtime() and adapter.stopped == ["1", "2"]


async def test_failed_boot(repo: Repository, adapter: FakeColab) -> None:
    adapter.broken = True
    cfg = Config()
    cfg.server.tunnel_key = "offline-test"
    with pytest.raises(RuntimeError, match="failed"):
        await RuntimeManager(cfg, repo, adapter).ensure_ready()
    assert adapter.stopped == ["1"] and not repo.runtime()


async def test_external(repo: Repository, adapter: FakeColab) -> None:
    cfg = Config(endpoint="http://localhost:8000/v1")
    assert (await RuntimeManager(cfg, repo, adapter).ensure_ready()).url == cfg.endpoint
    assert not adapter.created


def test_programs(workspace: Path) -> None:
    cfg = Config()
    for profile in ("ollama", "llamacpp", "custom"):
        cfg.server.profile = profile
        cfg.server.model = "/content/m.gguf"
        script = workspace / "setup.py"
        script.write_text("print('hello')")
        cfg.server.custom_script = str(script)
        program = ast.parse(bootstrap(cfg), mode="eval").body
        assert isinstance(program, ast.Call)
        compile(ast.literal_eval(program.args[0]), "remote", "exec")


def test_adapter() -> None:
    cli = ColabCLI(Config().colab)
    cli.windows = True
    assert "'two words'" in cli.command("exec", "-s", "two words")[-1]
    assert decode("é".encode("utf-16")) == "é"
    assert parse_sessions("[test] vm | Hardware: T4 | Shape: default")[0].remote_id == "test"


async def test_wsl_probe_and_stdin(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = Config()
    cfg.colab.wsl_distro = "Ubuntu"
    cli = ColabCLI(cfg.colab)
    cli.windows = True
    monkeypatch.setattr(shutil, "which", lambda _: "wsl.exe")
    run = AsyncMock(
        side_effect=[
            ExecResult("* Ubuntu    Stopped   1"),
            ExecResult("* Ubuntu    Running   2"),
            ExecResult("/home/u/.local/bin/colab"),
            ExecResult("[colab] No active sessions found on server."),
            ExecResult("ok"),
        ]
    )
    monkeypatch.setattr(colab_cli, "run", run)
    assert not (await cli.check_available()).available
    assert (await cli.check_available()).available
    assert "command -v colab" in run.await_args_list[2].args[0][-1]
    code = "print('é')"
    result = await cli.exec_python("ca-test", code, 42)
    argv, stdin, timeout = run.await_args_list[-1].args
    assert argv[:4] == ["wsl.exe", "-d", "Ubuntu", "-e"]
    assert code not in argv[-1] and stdin == code + "\n" and timeout == 42 and result.stdout == "ok"


async def test_native_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    cli = ColabCLI(Config().colab)
    cli.windows = False
    run = AsyncMock(return_value=ExecResult(""))
    monkeypatch.setattr(colab_cli, "run", run)
    cpu = await cli.create_runtime("CPU")
    assert run.await_args_list[-1].args[0] == ["colab", "new", "-s", cpu.remote_id]
    gpu = await cli.create_runtime("T4")
    assert run.await_args_list[-1].args[0][-2:] == ["--gpu", "T4"]
    await cli.stop_runtime(gpu.remote_id)
    assert run.await_args_list[-1].args[0] == ["colab", "stop", "-s", gpu.remote_id]


async def test_remote_shell_forwards_both_streams(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    cli = ColabCLI(Config().colab)
    run = AsyncMock(return_value=ExecResult(""))
    monkeypatch.setattr(colab_cli, "run", run)
    await cli.exec_script("vm", "echo 'a quoted value'", 30)
    source = run.await_args_list[-1].args[1]
    cell = tmp_path / "cell.py"
    cell.write_text(source, encoding="utf-8")
    with (
        patch(
            "subprocess.run",
            return_value=subprocess.CompletedProcess([], 3, "output", "diagnostic"),
        ),
        pytest.raises(SystemExit) as exc,
    ):
        runpy.run_path(str(cell))
    assert exc.value.code == 3
    captured = capsys.readouterr()
    assert captured.out == "output" and captured.err == "diagnostic"


def test_authenticated_gateway(llm: MockLLM) -> None:
    env = dict(os.environ, AGENT_BEARER="offline-test", AGENT_PORT=llm.url.split(":")[-1])
    with subprocess.Popen(
        [sys.executable, "-c", GATEWAY], env=env, stdout=subprocess.PIPE, text=True
    ) as server:
        try:
            assert server.stdout
            port = int(server.stdout.readline())
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
                assert client.get("/api/tags").status_code == 401
                client.headers["Authorization"] = "Bearer offline-test"
                assert client.post("/api/pull").status_code == 404
                llm.reply("accepted")
                assert client.post("/v1/chat/completions", json={"stream": False}).is_success
                assert llm.requests == [{"stream": False}]
        finally:
            server.terminate()
            server.wait(timeout=10)
