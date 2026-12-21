import sys
from pathlib import Path

from colab_agent.agent.tools.shell import run_local_shell


async def test_shell(workspace: Path) -> None:
    cmd = f'"{sys.executable}" -c "print(42)"'
    result = await run_local_shell(workspace, 100, 10, cmd).execute()
    assert result.status == "ok" and "42" in result.output
    cmd = f'"{sys.executable}" -c "print(1234567890*10**100)"'
    assert len((await run_local_shell(workspace, 20, 10, cmd).execute()).output) <= 20


async def test_timeout(workspace: Path) -> None:
    cmd = f'"{sys.executable}" -c "import time;time.sleep(20)"'
    assert (await run_local_shell(workspace, 100, 1, cmd).execute()).status == "timeout"
