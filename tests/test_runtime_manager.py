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
from colab_agent.runtime.base import AccountUsage, ExecResult, RuntimeInfo
from colab_agent.runtime.colab_cli import (
    AllocationUnavailable,
    ColabCLI,
    decode,
    parse_sessions,
)
from colab_agent.runtime.gpu import (
    GpuAvailabilityTracker,
    auto_gpu_candidates,
    canonical_gpu,
)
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


def test_auto_gpu_candidates_and_tracker() -> None:
    assert canonical_gpu("Tesla T4") == "T4"
    assert canonical_gpu("NVIDIA A100-SXM4-40GB") == "A100"
    assert canonical_gpu("NONE") == "CPU"
    assert auto_gpu_candidates("qwen2.5-coder:7b", eligible_gpus=("G4", "A100", "L4", "T4")) == [
        "L4",
        "T4",
        "A100",
        "G4",
    ]
    assert auto_gpu_candidates("deepseek-r1:70b", eligible_gpus=("G4", "A100", "L4", "T4")) == [
        "A100",
        "G4",
        "L4",
        "T4",
    ]
    assert auto_gpu_candidates("qwen3.6:27b", custom_order=("T4", "L4", "CPU")) == [
        "T4",
        "L4",
        "CPU",
    ]
    assert auto_gpu_candidates("qwen2.5-coder:7b", eligible_gpus=()) == ["CPU"]

    tracker = GpuAvailabilityTracker(ttl_s=60.0)
    tracker.mark_unavailable("L4", 503, now=100.0)
    tracker.mark_unavailable("T4", 502, now=110.0)
    ordered = auto_gpu_candidates(
        "qwen2.5-coder:7b",
        eligible_gpus=("A100", "L4", "T4"),
        unavailable=tracker.active_failures(now=120.0),
    )
    assert ordered == ["A100", "L4", "T4"]
    assert tracker.snapshot(now=120.0) == {
        "L4": {"status": 503, "age_s": 20},
        "T4": {"status": 502, "age_s": 10},
    }
    assert tracker.active_failures(now=200.0) == {}


async def test_auto_gpu_fallback_and_reuse(
    repo: Repository, adapter: FakeColab, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = Config()
    cfg.server.tunnel_key = "offline-test"
    cfg.colab.gpu = "AUTO"
    notes: list[str] = []
    tracker = GpuAvailabilityTracker()
    monkeypatch.setattr(
        adapter,
        "account_usage",
        AsyncMock(return_value=AccountUsage(balance=100.0, eligible_gpus=("L4", "T4", "A100"))),
    )
    requested: list[str] = []

    async def flaky_create(gpu: str) -> RuntimeInfo:
        requested.append(gpu)
        if gpu == "L4":
            raise AllocationUnavailable("L4", 503)
        adapter.created += 1
        return RuntimeInfo(str(adapter.created), gpu)

    monkeypatch.setattr(adapter, "create_runtime", flaky_create)
    manager = RuntimeManager(cfg, repo, adapter, notify=notes.append, tracker=tracker)
    monkeypatch.setattr(manager, "healthcheck", AsyncMock(return_value=8))

    first = await manager.ensure_ready()
    assert requested == ["L4", "T4"]
    assert first.remote_id == "1"
    assert "L4" in tracker.active_failures() and "T4" not in tracker.active_failures()
    assert any("L4 unavailable (HTTP 503). Trying T4" in note for note in notes)

    # Reusing in AUTO mode must keep the live runtime without reallocating.
    second = await manager.ensure_ready()
    assert second.remote_id == "1" and requested == ["L4", "T4"]


async def test_auto_gpu_all_exhausted(
    repo: Repository, adapter: FakeColab, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = Config()
    cfg.server.tunnel_key = "offline-test"
    cfg.colab.gpu = "AUTO"
    cfg.colab.fallback_gpus = ["A100", "L4"]
    tracker = GpuAvailabilityTracker()

    async def always_unavailable(gpu: str) -> RuntimeInfo:
        raise AllocationUnavailable(gpu, 503)

    monkeypatch.setattr(adapter, "create_runtime", always_unavailable)
    manager = RuntimeManager(cfg, repo, adapter, tracker=tracker)
    with pytest.raises(AllocationUnavailable) as exc:
        await manager.ensure_ready()
    assert exc.value.gpu == "AUTO"
    assert exc.value.tried == (("A100", 503), ("L4", 503))
    assert set(tracker.active_failures()) == {"A100", "L4"}
