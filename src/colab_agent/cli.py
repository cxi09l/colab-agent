from __future__ import annotations

import asyncio
import platform
import shutil
import signal
import sqlite3
import sys
from collections.abc import Awaitable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Annotated, Any

import httpx
import typer
from rich.panel import Panel
from rich.text import Text
from typer.core import TyperGroup

from .agent.loop import AgentLoop
from .config import Config, init_config, load_config
from .constants import NAME
from .runtime.colab_cli import ColabCLI
from .runtime.manager import RuntimeManager
from .storage.db import connect
from .storage.exporter import export as export_session
from .storage.repository import Repository
from .ui import commands
from .ui.banner import banner
from .ui.prompts import prompt
from .ui.renderer import Renderer
from .ui.theme import console


class Group(TyperGroup):
    def parse_args(self, ctx: Any, args: list[str]) -> list[str]:
        if "--resume" in args:
            i = args.index("--resume") + 1
            if i == len(args) or args[i].startswith("-"):
                args.insert(i, "?")
        return list(super().parse_args(ctx, args))


app = typer.Typer(
    name=NAME,
    cls=Group,
    invoke_without_command=True,
    add_completion=False,
    pretty_exceptions_enable=False,
    help="Terminal coding assistant with local history and optional Google Colab compute.",
)
ERRORS = (TypeError, ValueError, RuntimeError, OSError, sqlite3.Error, httpx.HTTPError)


def report(exc: Exception) -> None:
    console(stderr=True).print(
        Panel(Text(str(exc) or type(exc).__name__), title=NAME, border_style="red")
    )


@contextmanager
def database(cfg: Config) -> Iterator[Repository]:
    try:
        with closing(connect(cfg.storage.db_path)) as db:
            yield Repository(db)
    except ERRORS as exc:
        report(exc)
        raise typer.Exit(1) from exc


def run(coro: Awaitable[None]) -> None:
    async def main() -> None:
        await coro

    try:
        asyncio.run(main())
    except KeyboardInterrupt as exc:
        raise typer.Exit(130) from exc


async def interactive(agent: AgentLoop, ui: Renderer) -> None:
    history = [m.content for m in agent.repo.messages(agent.sid) if m.role == "user"]
    session = prompt(agent.root, history)
    banner(ui.console, agent)
    loop = asyncio.get_running_loop()
    while True:
        try:
            line = (await session.prompt_async()).strip()
            if not line:
                continue
            task = asyncio.current_task()

            def cancel(*_: Any, active: asyncio.Task[Any] | None = task) -> None:
                if active:
                    loop.call_soon_threadsafe(active.cancel)

            previous = signal.signal(signal.SIGINT, cancel)
            try:
                if line.startswith("/"):
                    if not await commands.route(line, agent, ui.console):
                        break
                else:
                    answer = await agent.turn(line)
                    if not ui.console.is_terminal:
                        ui.console.print(answer)
            finally:
                signal.signal(signal.SIGINT, previous)
        except (KeyboardInterrupt, asyncio.CancelledError):
            current = asyncio.current_task()
            if current:
                current.uncancel()
            ui.notify("Cancelled")
        except EOFError:
            break
        except ERRORS as exc:
            report(exc)


async def chat(cfg: Config, repo: Repository) -> None:
    root = Path.cwd().resolve()
    ui = Renderer(not bool(cfg.prompt))
    sid = cfg.resume
    if sid == "?":
        sid = await commands.select(ui.console, repo)
    if not sid and cfg.continue_session:
        previous = repo.sessions(root)
        sid = previous[0].id if previous else ""
    if sid:
        repo.session(sid)
    manager = RuntimeManager(cfg, repo, ColabCLI(cfg.colab), ui.notify)
    with ui.status("Checking runtime"):
        await manager.ensure_ready()
    if not sid:
        sid = repo.create(root, cfg.server.profile, cfg.server.model).id
    agent = AgentLoop(root, sid, manager, ui)
    try:
        if cfg.prompt:
            typer.echo(await agent.turn(cfg.prompt))
        else:
            await interactive(agent, ui)
    finally:
        if manager.state and manager.state.remote_id and not cfg.colab.keep_alive_on_exit:
            await manager.stop()


@app.callback()
def main(
    ctx: typer.Context,
    profile: Annotated[str | None, typer.Option(help="ollama, llamacpp or custom")] = None,
    model: Annotated[str | None, typer.Option(help="Model ID or GGUF path")] = None,
    gpu: Annotated[
        str | None, typer.Option(help="Colab accelerator (AUTO, T4, L4, A100, H100, G4, CPU)")
    ] = None,
    endpoint: Annotated[str | None, typer.Option(help="OpenAI-compatible base URL")] = None,
    no_colab: Annotated[bool | None, typer.Option("--no-colab", help="Use a local server")] = None,
    mode: Annotated[str | None, typer.Option(help="ask, auto-edits or yolo")] = None,
    resume: Annotated[str | None, typer.Option("--resume", metavar="[ID]")] = None,
    continue_session: Annotated[bool | None, typer.Option("--continue", "-c")] = None,
    prompt_text: Annotated[
        str | None, typer.Option("--prompt", "-p", help="Run one turn without interactive approval")
    ] = None,
) -> None:
    try:
        cfg = load_config(
            Path.cwd(),
            profile=profile,
            model=model,
            gpu=gpu,
            endpoint=endpoint,
            no_colab=no_colab,
            mode=mode,
            resume=resume,
            prompt=prompt_text,
            **{"continue": continue_session},
        )
    except (OSError, ValueError, TypeError) as exc:
        report(exc)
        raise typer.Exit(2) from exc
    ctx.obj = cfg
    if not ctx.invoked_subcommand:
        with database(cfg) as repo:
            run(chat(cfg, repo))


@app.command()
def init() -> None:
    """Create the global configuration without overwriting existing settings."""
    try:
        typer.echo(init_config())
    except OSError as exc:
        report(exc)
        raise typer.Exit(1) from exc


@app.command()
def sessions(ctx: typer.Context) -> None:
    """List saved conversations."""
    with database(ctx.obj) as repo:
        commands.sessions(console(), repo)


@app.command()
def search(ctx: typer.Context, query: str) -> None:
    """Search conversation messages."""
    with database(ctx.obj) as repo:
        commands.search(console(), repo, query)


@app.command()
def export(
    ctx: typer.Context,
    session_id: str,
    fmt: Annotated[str, typer.Option("--format")] = "md",
    output: Annotated[Path | None, typer.Option("--output")] = None,
) -> None:
    """Write a Markdown or JSON transcript."""
    with database(ctx.obj) as repo:
        typer.echo(export_session(repo, session_id, fmt, ctx.obj.storage.export_dir, output))


@app.command()
def doctor(ctx: typer.Context) -> None:
    """Diagnose local requirements. Optional services may be absent."""
    cfg: Config = ctx.obj
    out = console()
    out.print(f"Python {platform.python_version()} · {platform.system()} · config valid")
    out.print("uv · " + (shutil.which("uv") or "optional, unavailable"))
    with database(cfg) as repo:
        out.print(f"SQLite {sqlite3.sqlite_version} · " + ("FTS5" if repo.fts else "LIKE fallback"))
        status = asyncio.run(ColabCLI(cfg.colab).check_available())
        label = "google-colab-cli" + (" / WSL2" if sys.platform == "win32" else "")
        out.print(
            Panel(
                Text(status.detail),
                title=label,
                border_style="green" if status.available else "yellow",
            )
        )


async def lifecycle(action: str, manager: RuntimeManager) -> None:
    if action == "status":
        await commands.status(console(), manager)
        return
    if action == "gpus":
        await commands.gpus(console(), manager)
        return
    if not manager.cfg.managed:
        raise ValueError("Disable --endpoint and --no-colab to manage a VM")
    if action == "stop":
        await manager.stop()
        typer.echo("Stopped")
    else:
        state = await manager.restart() if action == "restart" else await manager.ensure_ready()
        typer.echo(f"{state.gpu} · {state.url} · {state.latency_ms} ms")


def manage(ctx: typer.Context, action: str) -> None:
    cfg: Config = ctx.obj
    with database(cfg) as repo:
        run(lifecycle(action, RuntimeManager(cfg, repo, ColabCLI(cfg.colab))))


@app.command()
def status(ctx: typer.Context) -> None:
    """Show the current endpoint, GPU and database."""
    manage(ctx, "status")


@app.command()
def gpus(ctx: typer.Context) -> None:
    """Show Colab account GPU eligibility and compute-unit balance."""
    manage(ctx, "gpus")


@app.command()
def start(ctx: typer.Context) -> None:
    """Start or reuse the managed VM."""
    manage(ctx, "start")


@app.command()
def stop(ctx: typer.Context) -> None:
    """Stop the managed VM."""
    manage(ctx, "stop")


@app.command()
def restart(ctx: typer.Context) -> None:
    """Replace the managed VM."""
    manage(ctx, "restart")
