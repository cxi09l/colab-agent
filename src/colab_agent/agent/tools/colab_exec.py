from pydantic import PositiveInt

from ...runtime.manager import RuntimeManager
from .base import Arguments, Prepared, ToolResult, truncate


class Python(Arguments):
    code: str
    timeout_s: PositiveInt | None = None


def run_colab(
    manager: RuntimeManager,
    *,
    code: str | None = None,
    command: str | None = None,
    timeout_s: int | None = None,
) -> Prepared:
    async def run() -> ToolResult:
        state = manager.state
        if not state or not state.remote_id:
            return ToolResult("No active managed Colab runtime", "error")
        await manager.verify_session(state.remote_id)
        cfg = manager.cfg.agent
        timeout = timeout_s or cfg.colab_exec_timeout_s
        if code is not None:
            result = await manager.adapter.exec_python(state.remote_id, code, timeout)
        else:
            result = await manager.adapter.exec_script(state.remote_id, command or "", timeout)
        output = f"exit {result.returncode}\n{result.stdout}\n{result.stderr}"
        return ToolResult(
            truncate(output, cfg.max_output_chars), "error" if result.returncode else "ok"
        )

    return Prepared(run)
