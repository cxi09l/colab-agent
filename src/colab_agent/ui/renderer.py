import json
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext

from rich.live import Live
from rich.markdown import Markdown
from rich.panel import Panel
from rich.spinner import Spinner
from rich.text import Text

from ..agent.tools.base import Prepared, ToolResult
from ..llm.types import ToolCall
from .approval import approval
from .diff_view import diff_view
from .theme import console


class Renderer:
    def __init__(self, interactive: bool):
        self.interactive = interactive
        self.console = console(stderr=not interactive)

    def notify(self, message: str) -> None:
        self.console.print(message, style="muted")

    def status(self, label: str) -> AbstractContextManager[object]:
        return self.console.status(label) if self.interactive else nullcontext()

    @contextmanager
    def stream(self, quiet: bool) -> Iterator[Callable[[str], None]]:
        if not self.interactive or quiet or not self.console.is_terminal:
            with self.status("Compacting history…" if quiet else "Thinking…"):
                yield lambda text: None
            return
        with Live(
            Spinner("dots", "Thinking…"),
            console=self.console,
            refresh_per_second=10,
            vertical_overflow="ellipsis",
        ) as live:
            yield lambda text: live.update(Markdown(text, code_theme="monokai"))

    def card(self, call: ToolCall, plan: Prepared) -> None:
        if not self.interactive and not plan.outside:
            return
        args = Text(json.dumps(call.arguments, ensure_ascii=False, indent=2))
        if plan.outside:
            args.append("\nWARNING · TARGET OUTSIDE WORKSPACE", style="bold red")
        self.console.print(
            Panel(
                args,
                title=Text(call.name),
                border_style="red" if plan.outside else "blue",
                title_align="left",
            )
        )
        if plan.diff:
            self.console.print(diff_view(plan.diff))

    async def approve(self, name: str) -> tuple[str, str]:
        if not self.interactive:
            return "n", "Interactive approval unavailable in single-turn mode"
        return await approval(name)

    def result(self, result: ToolResult) -> None:
        if self.interactive or result.status != "ok":
            self.console.print(
                f"  {result.status} · {result.output[:240]}",
                style="muted" if result.status == "ok" else "warn",
            )
