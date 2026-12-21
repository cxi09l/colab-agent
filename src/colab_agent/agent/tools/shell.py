import asyncio
import os
import signal
import sys
from pathlib import Path

from pydantic import PositiveInt

from ...constants import PROCESS_FLAGS
from .base import Arguments, Prepared, ToolResult, truncate


class Shell(Arguments):
    command: str
    timeout_s: PositiveInt | None = None


async def terminate(proc: asyncio.subprocess.Process) -> None:
    if sys.platform == "win32":
        kill = await asyncio.create_subprocess_exec(
            "taskkill",
            "/pid",
            str(proc.pid),
            "/t",
            "/f",
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
            creationflags=PROCESS_FLAGS,
        )
        await kill.wait()
        if proc.returncode is None:
            proc.kill()
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            return
    await proc.wait()


def run_local_shell(
    root: Path, limit: int, timeout: int, command: str, timeout_s: int | None = None
) -> Prepared:
    async def run() -> ToolResult:
        proc = await asyncio.create_subprocess_shell(
            command,
            cwd=root,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=os.name != "nt",
            creationflags=PROCESS_FLAGS,
        )
        assert proc.stdout is not None
        captured = bytearray()
        try:
            async with asyncio.timeout(timeout_s or timeout):
                while block := await proc.stdout.read(65536):
                    captured.extend(block[: max(0, limit * 4 + 4 - len(captured))])
                code = await proc.wait()
        except (TimeoutError, asyncio.CancelledError) as exc:
            await terminate(proc)
            if isinstance(exc, asyncio.CancelledError):
                raise
            return ToolResult("Command timed out", "timeout")
        text = f"exit {code}\n" + captured.decode(errors="replace")
        return ToolResult(truncate(text, limit), "error" if code else "ok")

    return Prepared(run)
