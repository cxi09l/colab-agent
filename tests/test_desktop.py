import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from conftest import FakeColab, MockLLM

from colab_agent.config import Config
from colab_agent.desktop.app import Bridge, document
from colab_agent.desktop.engine import Display, Engine, Event
from colab_agent.desktop.models import model_name, prepare_local, validate_hub
from colab_agent.runtime.base import AccountUsage, ExecResult, RuntimeInfo
from colab_agent.runtime.colab_cli import (
    ColabCLI,
    parse_balance,
    parse_ccu_info,
    parse_usage,
    run,
)
from colab_agent.runtime.manager import RuntimeManager
from colab_agent.storage.repository import Repository


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("qwen2.5-coder:7b", "qwen2.5-coder:7b"),
        ("qwen4:35b-a3b-q4_K_M", "qwen4:35b-a3b-q4_K_M"),
        ("deepseek-v4.1-flash:1214-cloud", "deepseek-v4.1-flash:1214-cloud"),
        ("https://huggingface.co/Example/Qwen-GGUF", "hf.co/Example/Qwen-GGUF"),
        ("hf.co/Example/Repo:Q4_K_M", "hf.co/Example/Repo:Q4_K_M"),
        ("https://huggingface.co/a/b/blob/main/Test.Q4_K_M.gguf", "hf.co/a/b:Test.Q4_K_M.gguf"),
        ("https://huggingface.co/a/b/resolve/main/test.gguf?download=true", "hf.co/a/b:test.gguf"),
    ],
)
def test_model_input(value: str, expected: str) -> None:
    assert model_name(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "--help",
        "file:///etc",
        "https://evil.local/a/b",
        "https://huggingface.co/owner/repo/blob/main/model.safetensors",
        "x; foo",
        "https://hf.co/u/r?token=secret",
    ],
)
def test_invalid_input(value: str) -> None:
    with pytest.raises(ValueError):
        model_name(value)


def test_assets() -> None:
    html = document()
    assert "pywebviewready" in html and "/*script*/" not in html and "/*style*/" not in html
    for item in (
        'id="balance"',
        'id="gpuStatus"',
        'id="refreshGpus"',
        'value="AUTO"',
        "Try Auto",
        "qwen4:35b-a3b",
        "deepseek-v4-pro:cloud",
        "deepseek-r1:8b",
    ):
        assert item in html


@pytest.mark.parametrize("windows", [False, True])
async def test_balance_readonly(windows: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    cli = ColabCLI(Config().colab)
    cli.windows = windows
    output = "Current balance: 123.45 compute units\nUsage rate: 3.00/hr\nActive assignments: 1"
    command = AsyncMock(return_value=ExecResult(output))
    monkeypatch.setattr("colab_agent.runtime.colab_cli.run", command)
    assert await cli.balance() == 123.45
    command.assert_awaited_once_with(cli.command("usage"), timeout=30)
    assert parse_balance("Current balance: 0 compute units") == 0
    assert parse_balance("Current balance: 1,23 compute units") == 1.23
    with pytest.raises(ValueError):
        parse_balance("Usage rate: 0.00/hr")


async def test_account_usage_and_eligibility(monkeypatch: pytest.MonkeyPatch) -> None:
    cli = ColabCLI(Config().colab)
    cli.windows = False
    stdout = "Current balance: 385.74 compute units\nUsage rate: 0.00/hr\nActive assignments: 0"
    stderr = (
        "2026-12-21 - DEBUG - Response Body: )]}'\n"
        '{"currentBalance":385.7425,"consumptionRateHourly":0,"assignmentsCount":0,'
        '"eligibleGpus":["G4","A100","L4","T4"],"ineligibleGpus":["H100"]}\n'
    )
    command = AsyncMock(return_value=ExecResult(stdout, stderr, 0))
    monkeypatch.setattr("colab_agent.runtime.colab_cli.run", command)
    usage = await cli.account_usage()
    command.assert_awaited_once_with(cli.command("--logtostderr", "usage"), timeout=30)
    assert usage == AccountUsage(
        balance=385.74,
        consumption_rate_hourly=0.0,
        assignments_count=0,
        eligible_gpus=("G4", "A100", "L4", "T4"),
        ineligible_gpus=("H100",),
    )
    assert parse_ccu_info("no json here") is None
    assert parse_usage("Current balance: 12,5 compute units\nUsage rate: 1,5/hr").balance == 12.5


async def test_account_usage_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    cli = ColabCLI(Config().colab)
    cli.windows = False
    stdout = "Current balance: 42.00 compute units\nUsage rate: 2.50/hr\nActive assignments: 1"
    command = AsyncMock(
        side_effect=[
            ExecResult("", "No such option: --logtostderr", 2),
            ExecResult(stdout, "", 0),
        ]
    )
    monkeypatch.setattr("colab_agent.runtime.colab_cli.run", command)
    usage = await cli.account_usage()
    assert usage == AccountUsage(
        balance=42.0,
        consumption_rate_hourly=2.5,
        assignments_count=1,
        eligible_gpus=None,
        ineligible_gpus=None,
    )
    assert command.await_count == 2


async def test_balance_unavailable(
    workspace: Path, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge = Bridge("google")
    try:
        cfg = Config()
        bridge._engine = Engine(workspace, cfg, repo, Display(lambda e: None), "google")
        monkeypatch.setattr("colab_agent.desktop.app.load_config", lambda _: Config())
        command = AsyncMock(side_effect=RuntimeError("private OAuth URL"))
        monkeypatch.setattr(ColabCLI, "account_usage", command)
        await bridge._read_balance()
        failed = [{"kind": "balanceLoading"}, {"kind": "balance", "units": None}]
        assert bridge.poll() == failed
        cfg.colab.colab_cli_path = "project-script"
        await bridge._read_balance()
        assert bridge.poll() == failed
        command.assert_awaited_once()
    finally:
        bridge._loop.close()


async def test_balance_emits_gpu_eligibility(
    workspace: Path, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge = Bridge("google")
    try:
        cfg = Config()
        bridge._engine = Engine(workspace, cfg, repo, Display(lambda e: None), "google")
        monkeypatch.setattr("colab_agent.desktop.app.load_config", lambda _: Config())
        monkeypatch.setattr(
            ColabCLI,
            "account_usage",
            AsyncMock(
                return_value=AccountUsage(
                    balance=99.5,
                    consumption_rate_hourly=1.2,
                    assignments_count=1,
                    eligible_gpus=("A100", "L4", "T4"),
                    ineligible_gpus=("H100",),
                )
            ),
        )
        monkeypatch.setattr(
            ColabCLI,
            "list_runtimes",
            AsyncMock(return_value=[RuntimeInfo("ca-123", "L4")]),
        )
        await bridge._read_balance()
        assert bridge.poll() == [
            {"kind": "balanceLoading"},
            {"kind": "balance", "units": 99.5},
            {
                "kind": "gpuEligibility",
                "eligible": ["A100", "L4", "T4"],
                "ineligible": ["H100"],
                "rate": 1.2,
                "assignments": 1,
                "sessions": [{"id": "ca-123", "gpu": "L4"}],
            },
        ]
    finally:
        bridge._loop.close()


async def test_engine_snapshot_includes_recent_unavailable(
    workspace: Path, repo: Repository
) -> None:
    events: list[Event] = []
    engine = Engine(workspace, Config(), repo, Display(events.append), "google")
    engine.gpu_tracker.mark_unavailable("A100", 503)
    engine.snapshot()
    state = events[-1]
    assert state["kind"] == "state"
    assert state["unavailable"]["A100"]["status"] == 503
    assert state["fallbackGpus"] == []


@pytest.mark.parametrize(
    ("source", "confirmed", "model"),
    [("local", False, "deepseek-v4.1-flash:1214-cloud"), ("google", True, "deepseek-v4-pro:cloud")],
)
async def test_cloud_consent(
    workspace: Path, repo: Repository, source: str, confirmed: bool, model: str
) -> None:
    engine = Engine(workspace, Config(), repo, Display(lambda e: None), source)
    with pytest.raises(ValueError, match="Ollama Cloud"):
        await engine.configure({"source": source, "model": model, "cloudConfirmed": confirmed})
    assert not engine.manager.state


async def test_progress_subprocess() -> None:
    marks: list[str] = []
    result = await run(
        [sys.executable, "-c", "print('COLAB_AGENT_PROGRESS::pull 20');print('done')"],
        progress=marks.append,
    )
    assert marks == ["pull 20"] and "done" in result.checked()


async def test_pull_and_hub(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def mock(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        if req.url.host == "huggingface.co":
            return httpx.Response(200, json={"siblings": [{"rfilename": "test.gguf"}]})
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": []})
        if req.url.path == "/api/pull":
            return httpx.Response(200, text=json.dumps({"total": 4, "completed": 3}))
        return httpx.Response(200, json={"done": True})

    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(mock), **kw)
    )
    await validate_hub("hf.co/a/b:test.gguf")
    with pytest.raises(ValueError):
        await validate_hub("hf.co/a/b:missing.gguf")
    events: list[Event] = []
    await prepare_local(11434, "model", Display(events.append).progress)
    assert any(e["percent"] == 75 for e in events)
    assert calls[-1] == "/api/generate"
    calls.clear()
    await prepare_local(11434, "deepseek-v4-pro:cloud", Display(events.append).progress)
    assert calls == ["/api/tags", "/api/pull", "/api/show"]


async def test_desktop_history_approval(
    workspace: Path, repo: Repository, llm: MockLLM, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[Event] = []
    ui = Display(events.append)
    cfg = Config()
    cfg.server.port = int(llm.url.rsplit(":", 1)[1])
    app = Engine(workspace, cfg, repo, ui, "local")
    monkeypatch.setattr("colab_agent.desktop.engine.installed", AsyncMock(return_value=[]))
    monkeypatch.setattr("colab_agent.desktop.engine.prepare_local", AsyncMock())
    await app.handle("init", {})
    assert not app.manager.state and not repo.sessions()
    await app.handle("configure", {"source": "local", "model": "test:1", "gpu": "T4"})
    llm.call("write_file", path="file.txt", content="hello")
    llm.reply("OK")
    task = asyncio.create_task(app.handle("chat", {"text": "write file"}))
    async with asyncio.timeout(30):
        while not ui.pending:
            await asyncio.sleep(0.01)
    assert not (workspace / "file.txt").exists()
    ui.answer({"id": events[-1]["id"], "choice": "y"})
    await task
    assert (workspace / "file.txt").read_text() == "hello"
    sid = app.sid
    await app.handle("new", {})
    assert not app.sid
    await app.handle("resume", {"sid": sid})
    app.snapshot()
    assert events[-1]["messages"][-1]["text"] == "OK"
    assert "api_key" not in events[-1]


async def test_cancel_release(
    repo: Repository, adapter: FakeColab, monkeypatch: pytest.MonkeyPatch
) -> None:
    ready = asyncio.Event()

    async def create(gpu: str) -> RuntimeInfo:
        ready.set()
        await asyncio.sleep(0.05)
        return RuntimeInfo("new", gpu)

    monkeypatch.setattr(adapter, "create_runtime", create)
    cfg = Config()
    cfg.server.tunnel_key = "offline-test"
    manager = RuntimeManager(cfg, repo, adapter)
    task = asyncio.create_task(manager.ensure_ready())
    await ready.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert adapter.stopped == ["new"] and not repo.runtime()


@pytest.mark.parametrize("status", [502, 503, 504])
async def test_allocation_guidance(monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    from colab_agent.runtime.base import ExecResult
    from colab_agent.runtime.colab_cli import AllocationUnavailable, ColabCLI

    call = AsyncMock(
        return_value=ExecResult(
            "", f"[colab] Backend returned HTTP {status} while allocating A100.", 1
        )
    )
    monkeypatch.setattr("colab_agent.runtime.colab_cli.run", call)
    with pytest.raises(AllocationUnavailable) as failure:
        await ColabCLI(Config().colab).create_runtime("A100")
    assert failure.value.gpu == "A100" and failure.value.status == status
    call.assert_awaited_once()
