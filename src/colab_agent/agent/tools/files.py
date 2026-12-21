from __future__ import annotations

import difflib
import fnmatch
import os
import re
import tempfile
from collections.abc import Iterator
from pathlib import Path

from pydantic import Field, PositiveInt

from .base import Arguments, Prepared, ToolResult, truncate


class Read(Arguments):
    path: str
    start_line: PositiveInt | None = None
    end_line: PositiveInt | None = None


class ListFiles(Arguments):
    path: str = "."
    pattern: str = "*"
    max_depth: int = Field(default=3, ge=0, le=100)


class Grep(Arguments):
    query: str
    path: str = "."
    glob: str | None = None
    max_results: PositiveInt = 50


class Write(Arguments):
    path: str
    content: str


class Edit(Arguments):
    path: str
    old_text: str = Field(min_length=1)
    new_text: str


def resolve(root: Path, path: str, *, outside: bool = False) -> Path:
    target = (root / Path(path).expanduser()).resolve()
    if not outside and not target.is_relative_to(root):
        raise ValueError(f"Outside workspace: {target}")
    return target


def walk(root: Path, base: Path, pattern: str = "*", depth: int = 100) -> Iterator[Path]:
    ignore = root / ".gitignore"
    skips = {
        ".git",
        ".venv",
        "node_modules",
        "__pycache__",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
    }
    if ignore.is_file() and not ignore.is_symlink():
        skips.update(
            line.strip().strip("/")
            for line in ignore.read_text(encoding="utf-8", errors="replace").splitlines()
            if line.strip() and not line.startswith(("#", "!"))
        )
    if not base.is_dir():
        raise ValueError(f"Not a directory: {base}")
    for parent, dirs, files in os.walk(base):
        if len(Path(parent).relative_to(base).parts) >= depth:
            dirs.clear()
        for name in sorted(dirs + files):
            child = Path(parent) / name
            relative = child.relative_to(root).as_posix()
            if (
                child.is_symlink()
                or not child.resolve().is_relative_to(root)
                or any(
                    fnmatch.fnmatchcase(name, p) or fnmatch.fnmatchcase(relative, p) for p in skips
                )
            ):
                if name in dirs:
                    dirs.remove(name)
            elif (
                name in files
                and child.is_file()
                and (fnmatch.fnmatch(name, pattern) or child.match(pattern))
            ):
                yield child


def unified(path: Path, before: str, after: str) -> str:
    lines = difflib.unified_diff(
        before.splitlines(True), after.splitlines(True), fromfile=str(path), tofile=str(path)
    )
    return "".join(
        line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in lines
    )


class Files:
    def __init__(self, root: Path, limit: int):
        self.root = root.resolve()
        self.limit = limit

    def read_file(
        self, path: str, start_line: int | None = None, end_line: int | None = None
    ) -> Prepared:
        async def run() -> ToolResult:
            target = resolve(self.root, path)
            if not target.is_file():
                raise ValueError(f"Not a file: {target}")
            output = ""
            with target.open(encoding="utf-8") as file:
                for i, line in enumerate(file, 1):
                    if end_line and i > end_line:
                        break
                    if i >= (start_line or 1):
                        output += f"{i}: {line}"
                        if len(output) > self.limit:
                            break
            return ToolResult(truncate(output, self.limit))

        return Prepared(run)

    def list_files(self, path: str = ".", pattern: str = "*", max_depth: int = 3) -> Prepared:
        async def run() -> ToolResult:
            output = ""
            for item in walk(self.root, resolve(self.root, path), pattern, max_depth):
                output += item.relative_to(self.root).as_posix() + "\n"
                if len(output) > self.limit:
                    break
            return ToolResult(truncate(output, self.limit))

        return Prepared(run)

    def grep_files(
        self, query: str, path: str = ".", glob: str | None = None, max_results: int = 50
    ) -> Prepared:
        async def run() -> ToolResult:
            try:
                regex = re.compile(query)
            except re.error:
                regex = re.compile(re.escape(query))
            output = ""
            count = 0
            for file in walk(self.root, resolve(self.root, path), glob or "*"):
                try:
                    with file.open(encoding="utf-8") as lines:
                        for i, line in enumerate(lines, 1):
                            if regex.search(line):
                                count += 1
                                output += f"{file.relative_to(self.root)}:{i}:{line.rstrip()}\n"
                                if count >= max_results or len(output) > self.limit:
                                    return ToolResult(truncate(output, self.limit))
                except (UnicodeDecodeError, OSError):
                    continue
            return ToolResult(output)

        return Prepared(run)

    def write_file(self, path: str, content: str) -> Prepared:
        return self.change(path, None, content)

    def edit_file(self, path: str, old_text: str, new_text: str) -> Prepared:
        return self.change(path, old_text, new_text)

    def change(self, path: str, old: str | None, new: str) -> Prepared:
        target = resolve(self.root, path, outside=True)
        original = target.read_bytes() if target.exists() else None
        before = (original or b"").decode("utf-8")
        if old is not None:
            if "\r\n" in before and "\r\n" not in old:
                old = old.replace("\n", "\r\n")
                new = new.replace("\r\n", "\n").replace("\n", "\r\n")
            if not old or before.count(old) != 1:
                raise ValueError("old_text must occur exactly once")
            new = before.replace(old, new, 1)

        async def run() -> ToolResult:
            if (
                target.resolve() != target
                or (target.read_bytes() if target.exists() else None) != original
            ):
                raise ValueError("Path or content changed after preview")
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as file:
                tmp = Path(file.name)
                file.write(new.encode("utf-8"))
            try:
                if original is not None:
                    tmp.chmod(target.stat().st_mode & 0o777)
                tmp.replace(target)
            finally:
                tmp.unlink(missing_ok=True)
            return ToolResult(f"Saved {target}")

        return Prepared(run, unified(target, before, new), not target.is_relative_to(self.root))
