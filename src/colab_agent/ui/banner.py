from rich.console import Console
from rich.panel import Panel
from rich.text import Text

from ..agent.loop import AgentLoop
from ..constants import NAME, VERSION


def banner(console: Console, agent: AgentLoop) -> None:
    server = agent.cfg.server
    session = agent.repo.session(agent.sid)
    state = agent.manager.state
    label = "stopped"
    if state:
        label = (
            f"Colab {state.gpu} · {state.latency_ms} ms"
            if state.remote_id
            else f"External · {state.url}"
        )
    text = Text(f"{server.profile} / {server.model}  ·  {label}\n")
    text.append(f"{agent.root}\n{session.id}  {session.title}", style="dim")
    if agent.permissions.mode == "yolo":
        text.append("  ⚠ YOLO", style="bold yellow")
    text.append("   /help", style="cyan")
    console.print(
        Panel(
            text, title=f"{NAME} {VERSION}", title_align="left", border_style="cyan", expand=False
        )
    )
