import asyncio
import re
import shlex
import shutil
import sys
import uuid
from collections.abc import Callable

from ..config import Colab
from ..constants import PROCESS_FLAGS
from .base import AvailabilityStatus, ColabAdapter, ExecResult, RuntimeInfo

INSTALL = "Run 'uv tool install google-colab-cli', then 'colab sessions' and complete OAuth."
WSL = (
    "Install WSL2 with 'wsl --install' or select a WSL2 distro in colab.wsl_distro. Inside Linux: "
    + INSTALL
)


class AllocationUnavailable(RuntimeError):
    def __init__(self, gpu: str, status: int):
        self.gpu = gpu
        self.status = status
        super().__init__(
            f"Colab could not allocate a {gpu} runtime (HTTP {status}). "
            "Try again later or select a different accelerator. "
            "For first-time access, review the terms at https://colab.research.google.com/."
        )


def decode(data: bytes) -> str:
    return data.decode("utf-16-le" if b"\x00" in data else "utf-8", errors="replace").lstrip(
        "\ufeff"
    )


async def run(
    argv: list[str],
    payload: str = "",
    timeout: int = 30,
    progress: Callable[[str], None] | None = None,
) -> ExecResult:
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        creationflags=PROCESS_FLAGS,
    )
    try:
        if progress is None:
            out, err = await asyncio.wait_for(proc.communicate(payload.encode()), timeout)
        else:
            assert proc.stdout and proc.stderr and proc.stdin
            async with asyncio.timeout(timeout):
                proc.stdin.write(payload.encode())
                proc.stdin.close()
                async with asyncio.TaskGroup() as group:
                    errors = group.create_task(proc.stderr.read())
                    chunks = bytearray()
                    pending = b""
                    while chunk := await proc.stdout.read(65536):
                        chunks.extend(chunk)
                        *lines, pending = (pending + chunk).split(b"\n")
                        pending = pending[-1024:]
                        for line in lines:
                            if line.startswith(b"COLAB_AGENT_PROGRESS::"):
                                progress(decode(line).strip().split("::", 1)[1])
                    await proc.wait()
                out, err = bytes(chunks), errors.result()
    except (TimeoutError, asyncio.CancelledError):
        if proc.returncode is None:
            proc.kill()
        await proc.wait()
        raise
    return ExecResult(decode(out), decode(err), proc.returncode or 0)


def parse_sessions(output: str) -> list[RuntimeInfo]:
    rows = re.findall(r"^\[([^\]]+)\]\s+[^|]+\|\s*Hardware:\s*([^|\n]+)", output, re.MULTILINE)
    return [RuntimeInfo(name, gpu.strip()) for name, gpu in rows if name != "?"]


def parse_balance(output: str) -> float:
    match = re.search(
        r"Current balance:\s*(-?\d+(?:[.,]\d+)?)\s+compute units?\b",
        output,
        re.IGNORECASE,
    )
    if not match:
        raise ValueError("Colab balance unavailable")
    return float(match[1].replace(",", "."))


class ColabCLI(ColabAdapter):
    def __init__(self, cfg: Colab):
        self.binary = cfg.colab_cli_path
        self.windows = sys.platform == "win32"
        self.distro = cfg.wsl_distro
        self.progress: Callable[[str], None] | None = None

    def command(self, *args: str, probe: bool = False) -> list[str]:
        argv = [self.binary, *args]
        if not self.windows:
            return argv
        distro = ["-d", self.distro] if self.distro else []
        line = (
            'export PATH="$HOME/.local/bin:$PATH"; '
            + ("command -v " if probe else "exec ")
            + shlex.join(argv)
        )
        return ["wsl.exe", *distro, "-e", "bash", "-lc", line]

    async def check_available(self) -> AvailabilityStatus:
        try:
            if self.windows:
                if not shutil.which("wsl.exe"):
                    return AvailabilityStatus(False, WSL)
                listing = await run(["wsl.exe", "-l", "-v"], timeout=10)
                lines = listing.stdout.splitlines()
                if not any(
                    (
                        line.strip().lstrip("* ").startswith(self.distro + " ")
                        if self.distro
                        else line.strip().startswith("*")
                    )
                    and line.rstrip().endswith(" 2")
                    for line in lines
                ):
                    return AvailabilityStatus(False, WSL)
                if (await run(self.command(probe=True), timeout=15)).returncode:
                    return AvailabilityStatus(False, "Inside WSL2: " + INSTALL)
            elif not shutil.which(self.binary):
                return AvailabilityStatus(False, INSTALL)
            result = await run(self.command("sessions"), timeout=20)
            if result.returncode:
                return AvailabilityStatus(
                    False,
                    "Cannot verify Colab access. Run 'colab sessions' to authenticate and check connectivity.",
                )
            return AvailabilityStatus(True, "Authenticated" + (" via WSL2" if self.windows else ""))
        except (OSError, TimeoutError):
            return AvailabilityStatus(False, WSL if self.windows else INSTALL)

    async def list_runtimes(self) -> list[RuntimeInfo]:
        return parse_sessions((await run(self.command("sessions"))).checked())

    async def balance(self) -> float:
        result = await run(self.command("usage"), timeout=30)
        return parse_balance(result.checked())

    async def create_runtime(self, gpu: str) -> RuntimeInfo:
        name = "ca-" + uuid.uuid4().hex[:12]
        options = [] if gpu == "CPU" else ["--gpu", gpu]
        result = await run(self.command("new", "-s", name, *options), timeout=240)
        if result.returncode:
            match = re.search(
                r"\bHTTP\s+(502|503|504)\b", result.stderr + "\n" + result.stdout, re.IGNORECASE
            )
            if match:
                raise AllocationUnavailable(gpu, int(match[1]))
        result.checked()
        return RuntimeInfo(name, gpu)

    async def exec_python(self, runtime_id: str, code: str, timeout_s: int) -> ExecResult:
        command = self.command("exec", "-s", runtime_id, "--timeout", str(timeout_s))
        if self.progress and "COLAB_AGENT_READY::" in code:
            return await run(command, code + "\n", timeout_s, self.progress)
        return await run(command, code + "\n", timeout_s)

    async def exec_script(self, runtime_id: str, script: str, timeout_s: int) -> ExecResult:
        return await self.exec_python(
            runtime_id,
            "import subprocess, sys\n"
            f"_ca_result = subprocess.run(['bash','-lc',{script!r}], timeout={timeout_s}, "
            "capture_output=True, text=True, errors='replace')\n"
            "print(_ca_result.stdout, end='', flush=True)\n"
            "print(_ca_result.stderr, end='', file=sys.stderr, flush=True)\n"
            "if _ca_result.returncode: raise SystemExit(_ca_result.returncode)\n"
            "del _ca_result",
            timeout_s + 5,
        )

    async def stop_runtime(self, runtime_id: str) -> None:
        (await run(self.command("stop", "-s", runtime_id), timeout=90)).checked()
