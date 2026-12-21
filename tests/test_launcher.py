from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from colab_agent.launcher import ensure_initialized, is_cli_invocation, main, verify_bundle


def _load_build_script() -> ModuleType:
    script = Path(__file__).resolve().parent.parent / "scripts" / "build_exe.py"
    spec = importlib.util.spec_from_file_location("build_exe_test_module", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        ([], False),
        (["--google"], False),
        (["doctor"], True),
        (["init"], True),
        (["--help"], True),
        (["--cli"], True),
        (["--no-colab", "-p", "hello"], True),
        (["--endpoint=http://127.0.0.1:8000/v1"], True),
    ],
)
def test_is_cli_invocation(argv: list[str], expected: bool) -> None:
    assert is_cli_invocation(argv) is expected


def test_ensure_initialized_is_idempotent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))

    first = ensure_initialized()
    assert first.is_file()
    original = first.read_text(encoding="utf-8")

    second = ensure_initialized()
    assert second == first
    assert second.read_text(encoding="utf-8") == original


def test_verify_bundle_writes_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("colab_agent.launcher.importlib.import_module", lambda name: object())
    report = tmp_path / "out" / "check.txt"
    summary = verify_bundle(report)
    assert summary.startswith("OK colab-agent ")
    assert report.read_text(encoding="utf-8").strip() == summary


def test_launcher_dispatches_check_bundle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("colab_agent.launcher.importlib.import_module", lambda name: object())
    report = tmp_path / "check.txt"
    main(["--check-bundle", "--check-bundle-file", str(report)])
    assert report.read_text(encoding="utf-8").startswith("OK colab-agent ")


def test_build_script_includes_all_desktop_assets() -> None:
    build_exe = _load_build_script()
    args = build_exe.pyinstaller_args(name="ColabAgent", platform_name="win32")
    joined = "\n".join(args)
    for asset in ("index.html", "style.css", "app.js", "agent.ico"):
        assert asset in joined
    assert "--copy-metadata" in args
    assert "colab-agent" in args
    assert "webview" in args
    assert "pythonnet" in args
    assert "--icon" in args
