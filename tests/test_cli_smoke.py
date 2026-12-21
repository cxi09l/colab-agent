from contextlib import closing
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from conftest import MockLLM
from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.document import Document
from typer.testing import CliRunner

from colab_agent.cli import app
from colab_agent.config import load_config
from colab_agent.runtime.base import AccountUsage, AvailabilityStatus, RuntimeInfo
from colab_agent.runtime.colab_cli import ColabCLI
from colab_agent.storage.db import connect
from colab_agent.storage.repository import Repository
from colab_agent.ui import commands
from colab_agent.ui.prompts import Suggestions

runner = CliRunner()


def test_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        ColabCLI, "check_available", AsyncMock(return_value=AvailabilityStatus(False, "offline"))
    )
    monkeypatch.setattr(
        ColabCLI,
        "account_usage",
        AsyncMock(
            return_value=AccountUsage(
                balance=50.0,
                consumption_rate_hourly=0.0,
                assignments_count=0,
                eligible_gpus=("L4", "T4"),
                ineligible_gpus=("H100",),
            )
        ),
    )
    monkeypatch.setattr(
        ColabCLI,
        "list_runtimes",
        AsyncMock(return_value=[RuntimeInfo("ca-1", "L4")]),
    )
    for args in [
        ["--help"],
        ["doctor"],
        ["init"],
        ["sessions"],
        ["status"],
        ["gpus"],
        ["search", "missing"],
    ]:
        result = runner.invoke(app, args)
        assert result.exit_code == 0, (result.exception, result.output)
    gpus_out = runner.invoke(app, ["gpus"]).output
    assert "L4, T4" in gpus_out and "H100" in gpus_out
    assert "ca-1 (L4)" in gpus_out and "Auto fallback order" in gpus_out
    assert runner.invoke(app, ["init"]).exit_code != 0
    assert runner.invoke(app, ["--mode", "invalid", "status"]).exit_code == 2


def test_conversation(llm: MockLLM, workspace: Path) -> None:
    for args in [[], ["-c"]]:
        llm.reply("OK")
        result = runner.invoke(app, ["--endpoint", llm.url, *args, "-p", "question"])
        assert result.exit_code == 0, (result.exception, result.output)
        assert result.stdout.strip() == "OK"
    with closing(connect(load_config(workspace).storage.db_path)) as db:
        records = Repository(db).sessions()
        assert len(records) == 1 and records[0].count == 4
    sid = records[0].id
    llm.reply("resumed")
    assert (
        runner.invoke(app, ["--endpoint", llm.url, "--resume", sid, "-p", "third"]).exit_code == 0
    )
    assert (
        runner.invoke(app, ["export", sid, "--format", "md", "--output", "out.md"]).exit_code == 0
    )
    assert "resumed" in Path("out.md").read_text(encoding="utf-8")
    assert "question" in runner.invoke(app, ["search", "question"]).output


def test_no_implicit_consent(llm: MockLLM) -> None:
    llm.call("write_file", path="oops", content="bad")
    llm.reply("denied")
    result = runner.invoke(app, ["--endpoint", llm.url, "-p", "try"])
    assert result.exit_code == 0 and not Path("oops").exists()


def test_bare_resume(llm: MockLLM, monkeypatch: pytest.MonkeyPatch) -> None:
    choose = AsyncMock(return_value="")
    monkeypatch.setattr(commands, "select", choose)
    llm.reply("OK")
    result = runner.invoke(app, ["--endpoint", llm.url, "--resume", "-p", "hello"])
    assert result.exit_code == 0, (result.exception, result.output)
    choose.assert_awaited_once()


def test_completions(workspace: Path) -> None:
    (workspace / "a file.py").write_text("1")
    completer = Suggestions(workspace)
    for text, expected in [("look @a", '@"a file.py"'), ("/resu", "/resume")]:
        values = [c.text for c in completer.get_completions(Document(text), CompleteEvent())]
        assert expected in values
