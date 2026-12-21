from pathlib import Path

from prompt_toolkit.shortcuts import PromptSession
from rich.console import Console
from rich.table import Table
from rich.text import Text

from ..agent.loop import AgentLoop
from ..agent.permissions import Permissions
from ..config import Agent, Colab, Config, Server
from ..runtime.gpu import auto_gpu_candidates
from ..runtime.manager import RuntimeManager
from ..storage.exporter import export
from ..storage.repository import Repository
from .banner import banner

COMMANDS = {
    "/help": "Show this list",
    "/sessions": "List sessions",
    "/resume": "[id] Resume history",
    "/new": "Start a fresh session",
    "/search": "<query> Search all messages",
    "/export": "[md|json] [path] Export history",
    "/status": "Show server and DB",
    "/model": "<name> Change model",
    "/profile": "<ollama|llamacpp|custom> Change server",
    "/gpu": "<AUTO|T4|L4|A100|H100|G4|CPU> Select hardware",
    "/gpus": "Show Colab GPU eligibility, sessions and Auto order",
    "/mode": "<ask|auto-edits|yolo> Permissions",
    "/compact": "Summarize old turns",
    "/restart": "Replace managed VM",
    "/stop": "Release VM",
    "/clear": "Clear terminal",
    "/exit": "Quit",
}


def sessions(console: Console, repo: Repository) -> None:
    table = Table("ID", "Title", "Workspace", "Messages", "Last updated")
    for s in repo.sessions():
        table.add_row(s.id, s.title, s.workspace_path, str(s.count), s.updated_at)
    console.print(table)


def search(console: Console, repo: Repository, query: str) -> None:
    matches = repo.search(query)
    for sid, snippet in matches:
        line = Text(sid + "  " + snippet)
        line.highlight_regex("«[^»]+»", "bold yellow")
        console.print(line)
    if not matches:
        console.print("No matches")


async def status(console: Console, manager: RuntimeManager) -> None:
    cfg = manager.cfg
    record = manager.repo.runtime()
    console.print(f"Database · {cfg.storage.db_path.expanduser()}")
    if not cfg.managed:
        state = await manager.ensure_ready()
        console.print(f"External · {state.url} · {cfg.server.model}")
    elif record:
        await manager.verify_session(record.remote_id)
        ms = await manager.healthcheck(record.tunnel_url)
        label = f"healthy · {ms} ms" if ms is not None else "unreachable"
        console.print(
            f"{record.remote_id} · {record.gpu} · {record.profile} · {record.model} · {label}\n{record.tunnel_url}"
        )
    else:
        console.print(f"Stopped · {cfg.colab.gpu} · {cfg.server.profile} · {cfg.server.model}")


async def gpus(console: Console, manager: RuntimeManager) -> None:
    usage = await manager.adapter.account_usage()
    if usage is None:
        console.print("Colab GPU eligibility is unavailable for this adapter.")
    else:
        parts = [f"Balance · {usage.balance:.2f} compute units"]
        if usage.consumption_rate_hourly is not None:
            parts.append(f"Rate · {usage.consumption_rate_hourly:.2f}/hr")
        if usage.assignments_count is not None:
            parts.append(f"Active assignments · {usage.assignments_count}")
        console.print(" · ".join(parts))
        if usage.eligible_gpus is not None:
            eligible = ", ".join(usage.eligible_gpus) if usage.eligible_gpus else "none"
            console.print(f"Eligible GPUs · {eligible}")
        else:
            console.print("Eligible GPUs · unavailable from CLI output")
        if usage.ineligible_gpus:
            console.print(f"Ineligible GPUs · {', '.join(usage.ineligible_gpus)}")

    try:
        runtimes = await manager.adapter.list_runtimes()
    except (RuntimeError, ValueError, OSError):
        runtimes = None
    if runtimes is not None:
        if runtimes:
            active = ", ".join(f"{vm.remote_id} ({vm.gpu})" for vm in runtimes)
            console.print(f"Active Colab sessions · {active}")
        else:
            console.print("Active Colab sessions · none")

    order = auto_gpu_candidates(
        manager.cfg.server.model,
        eligible_gpus=usage.eligible_gpus if usage is not None else None,
        custom_order=manager.cfg.colab.fallback_gpus,
        unavailable=manager.tracker.active_failures(),
    )
    console.print(f"Auto fallback order ({manager.cfg.server.model}) · {' -> '.join(order)}")
    failures = manager.tracker.snapshot()
    if failures:
        recent = ", ".join(
            f"{gpu} (HTTP {info['status']}, {info['age_s']}s ago)" for gpu, info in failures.items()
        )
        console.print(f"Recently unavailable · {recent}", style="yellow")
    console.print(
        "Eligibility reflects your Google Colab account and region; "
        "live capacity is only confirmed when allocating.",
        style="dim",
    )


async def select(console: Console, repo: Repository) -> str:
    sessions(console, repo)
    if not repo.sessions():
        return ""
    return (await PromptSession[str]().prompt_async("Session ID > ")).strip()


def switch(agent: AgentLoop, sid: str) -> None:
    cfg = agent.cfg
    if sid:
        agent.repo.session(sid)
    else:
        sid = agent.repo.create(agent.root, cfg.server.profile, cfg.server.model).id
    agent.sid = sid
    agent.usage = 0
    agent.permissions = Permissions(cfg.agent.approval_mode)


def apply_setting(cfg: Config, cmd: str, arg: str) -> None:
    if cmd == "/gpu":
        cfg.colab = Colab.model_validate({**cfg.colab.model_dump(), "gpu": arg.upper()})
    elif cmd == "/model":
        cfg.server.model = arg
    else:
        cfg.server = Server.model_validate({**cfg.server.model_dump(), "profile": arg})


async def route(line: str, agent: AgentLoop, console: Console) -> bool:
    cmd, _, arg = line.partition(" ")
    arg = arg.strip()
    repo = agent.repo
    cfg = agent.cfg
    manager = agent.manager
    if cmd == "/exit":
        return False
    if cmd == "/help":
        for key, description in COMMANDS.items():
            console.print(f"{key:12} {description}")
    elif cmd == "/sessions":
        sessions(console, repo)
    elif cmd == "/search":
        search(console, repo, arg)
    elif cmd == "/export":
        fmt, _, path = arg.partition(" ")
        console.print(
            str(
                export(
                    repo,
                    agent.sid,
                    fmt or "md",
                    cfg.storage.export_dir,
                    Path(path) if path else None,
                )
            )
        )
    elif cmd in ("/resume", "/new"):
        sid = (arg or await select(console, repo)) if cmd == "/resume" else ""
        if sid or cmd == "/new":
            switch(agent, sid)
            banner(console, agent)
    elif cmd == "/mode":
        cfg.agent = Agent.model_validate({**cfg.agent.model_dump(), "approval_mode": arg})
        agent.permissions = Permissions(cfg.agent.approval_mode)
        console.print(f"Approval mode · {arg}", style="warn" if arg == "yolo" else "accent")
    elif cmd in ("/gpu", "/model", "/profile"):
        if not arg:
            raise ValueError(COMMANDS[cmd])
        old = cfg.model_copy(deep=True)
        apply_setting(cfg, cmd, arg)
        try:
            with agent.ui.status("Configuring server"):
                await manager.ensure_ready()
        except BaseException:
            cfg.server = old.server
            cfg.colab = old.colab
            raise
        repo.update_model(agent.sid, cfg.server.profile, cfg.server.model)
        banner(console, agent)
    elif cmd == "/compact":
        console.print("History compacted" if await agent.compact(True) else "Nothing to compact")
    elif cmd == "/status":
        await status(console, manager)
    elif cmd == "/gpus":
        await gpus(console, manager)
    elif cmd in ("/restart", "/stop"):
        if not cfg.managed:
            raise ValueError("This endpoint is externally managed")
        with agent.ui.status(cmd):
            if cmd == "/restart":
                await manager.restart()
            else:
                await manager.stop()
        banner(console, agent)
    elif cmd == "/clear":
        console.clear()
    else:
        console.print("Unknown command. Try /help")
    return True
