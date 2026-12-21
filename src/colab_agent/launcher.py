from __future__ import annotations

import importlib
import sys
from collections.abc import Sequence
from pathlib import Path

from .config import global_path, init_config
from .constants import VERSION
from .desktop.app import document

CLI_SUBCOMMANDS = frozenset(
    {"init", "sessions", "search", "export", "doctor", "status", "start", "stop", "restart"}
)
CLI_FLAGS = frozenset(
    {
        "-h",
        "--help",
        "--cli",
        "--profile",
        "--model",
        "--gpu",
        "--endpoint",
        "--no-colab",
        "--mode",
        "--resume",
        "-c",
        "--continue",
        "-p",
        "--prompt",
    }
)


def ensure_initialized() -> Path:
    """Create the personal global configuration on first launch if absent."""
    path = global_path()
    if path.is_file():
        return path
    try:
        return init_config()
    except FileExistsError:
        return path


def is_cli_invocation(argv: Sequence[str]) -> bool:
    """Return True when arguments request the terminal CLI rather than the desktop window."""
    for arg in argv:
        if arg in CLI_SUBCOMMANDS or arg in CLI_FLAGS:
            return True
        flag_name = arg.split("=", 1)[0]
        if flag_name in CLI_FLAGS:
            return True
    return False


def verify_bundle(report_path: Path | None = None) -> str:
    """Verify bundled metadata, desktop UI assets, icon and pywebview import."""
    html = document()
    if "pywebviewready" not in html or "/*script*/" in html or "/*style*/" in html:
        raise RuntimeError("Desktop HTML assets failed to assemble.")
    icon = Path(__file__).parent / "desktop" / "agent.ico"
    if not icon.is_file():
        raise RuntimeError(f"Desktop icon missing at {icon}")
    importlib.import_module("webview")
    summary = f"OK colab-agent {VERSION}"
    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(summary + "\n", encoding="utf-8")
    return summary


def main(argv: Sequence[str] | None = None) -> None:
    """Unified launcher for the standalone executable bundle."""
    args = list(sys.argv[1:] if argv is None else argv)

    if "--check-bundle" in args:
        report_path: Path | None = None
        if "--check-bundle-file" in args:
            idx = args.index("--check-bundle-file")
            if idx + 1 >= len(args):
                raise SystemExit("Missing path after --check-bundle-file")
            report_path = Path(args[idx + 1])
        summary = verify_bundle(report_path)
        if sys.stdout is not None:
            print(summary)
        return

    ensure_initialized()

    if is_cli_invocation(args):
        from .cli import app

        filtered = [arg for arg in args if arg != "--cli"]
        sys.argv = [sys.argv[0], *filtered]
        app()
        return

    from .desktop.app import main as desktop_main

    desktop_main()


if __name__ == "__main__":
    main()
