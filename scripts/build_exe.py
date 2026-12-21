"""Build a standalone Colab Agent executable using PyInstaller."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DESKTOP_ASSETS = ("index.html", "style.css", "app.js", "agent.ico")


def pyinstaller_args(
    *,
    name: str = "ColabAgent",
    onefile: bool = True,
    windowed: bool = True,
    dist_dir: Path | None = None,
    work_dir: Path | None = None,
    platform_name: str | None = None,
) -> list[str]:
    """Construct the PyInstaller argument list bundling all Colab Agent files."""
    target_platform = sys.platform if platform_name is None else platform_name
    dist = dist_dir or (ROOT / "dist")
    work = work_dir or (ROOT / "build" / "pyinstaller")
    sep = ";" if target_platform == "win32" else ":"

    args = [
        "--noconfirm",
        "--clean",
        "--onefile" if onefile else "--onedir",
        "--windowed" if windowed else "--console",
        "--name",
        name,
        "--paths",
        str(ROOT / "src"),
        "--distpath",
        str(dist),
        "--workpath",
        str(work),
        "--specpath",
        str(work),
        "--copy-metadata",
        "colab-agent",
        "--collect-submodules",
        "colab_agent",
        "--hidden-import",
        "webview",
        "--collect-all",
        "webview",
    ]

    desktop_dir = ROOT / "src" / "colab_agent" / "desktop"
    for filename in DESKTOP_ASSETS:
        asset = desktop_dir / filename
        args.extend(["--add-data", f"{asset}{sep}colab_agent/desktop"])

    if target_platform == "win32":
        args.extend(
            [
                "--icon",
                str(desktop_dir / "agent.ico"),
                "--collect-all",
                "pythonnet",
                "--collect-all",
                "clr_loader",
            ]
        )

    args.append(str(ROOT / "scripts" / "exe_entry.py"))
    return args


def built_executable_path(dist_dir: Path, name: str, onefile: bool) -> Path:
    suffix = ".exe" if sys.platform == "win32" else ""
    if onefile:
        return dist_dir / f"{name}{suffix}"
    return dist_dir / name / f"{name}{suffix}"


def verify_executable(exe_path: Path) -> str:
    """Run the built executable's headless bundle verification."""
    if not exe_path.is_file():
        raise FileNotFoundError(f"Expected built executable at {exe_path}")
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "bundle-check.txt"
        result = subprocess.run(
            [str(exe_path), "--check-bundle", "--check-bundle-file", str(report)],
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"Bundle check failed (exit {result.returncode}): {result.stderr or result.stdout}"
            )
        if not report.is_file():
            raise RuntimeError("Bundle check exited 0 but produced no verification report.")
        return report.read_text(encoding="utf-8").strip()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build standalone Colab Agent executable.")
    parser.add_argument("--name", default="ColabAgent", help="Output executable base name")
    parser.add_argument(
        "--onedir",
        action="store_true",
        help="Build a one-folder distribution instead of a single executable",
    )
    parser.add_argument(
        "--console",
        action="store_true",
        help="Keep a console window attached (useful for debugging)",
    )
    parser.add_argument(
        "--dist-dir",
        type=Path,
        default=ROOT / "dist",
        help="Output directory for the built executable",
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        default=ROOT / "build" / "pyinstaller",
        help="Temporary PyInstaller build/spec directory",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Run --check-bundle against the built executable to verify all assets",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    options = parse_args(argv)
    args = pyinstaller_args(
        name=options.name,
        onefile=not options.onedir,
        windowed=not options.console,
        dist_dir=options.dist_dir,
        work_dir=options.work_dir,
    )
    cmd = [sys.executable, "-m", "PyInstaller", *args]
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, cwd=ROOT, check=True, env=os.environ.copy())

    exe_path = built_executable_path(options.dist_dir, options.name, not options.onedir)
    print(f"Built executable: {exe_path}")
    if options.check:
        summary = verify_executable(exe_path)
        print(f"Verification passed: {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
