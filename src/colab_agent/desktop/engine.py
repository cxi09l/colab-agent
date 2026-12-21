from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx

from ..agent.loop import AgentLoop
from ..agent.tools.base import Prepared, ToolResult
from ..config import Agent, Config
from ..llm.types import ToolCall
from ..runtime.colab_cli import ColabCLI
from ..runtime.gpu import GpuAvailabilityTracker
from ..runtime.manager import RuntimeManager
from ..storage.exporter import export
from ..storage.repository import Repository
from .models import installed, is_cloud_model, model_name, prepare_local, validate_hub

Event = dict[str, Any]


class Display:
    def __init__(self, emit: Callable[[Event], None]):
        self.emit = emit
        self.pending: asyncio.Future[tuple[str, str]] | None = None
        self.sequence = 0
        self.last: tuple[str, int | None] | None = None

    def progress(self, label: str, value: int | None = None) -> None:
        if self.last != (label, value):
            self.emit({"kind": "progress", "label": label, "percent": value})
            self.last = (label, value)

    def notify(self, note: str) -> None:
        if note == "Cancelling allocation":
            self.progress("Cancelling allocation and releasing the runtime")
        elif note.startswith("Starting "):
            self.progress("Allocating a runtime with " + note.split()[1])
        elif note.startswith("pull"):
            _, _, amount = note.partition(" ")
            self.progress("Downloading file on Colab", int(amount) if amount.isdecimal() else None)
        else:
            self.progress(
                {
                    "Checking Colab access": "Checking Google sign-in",
                    "Replacing the previous managed runtime.": "Releasing previous runtime",
                    "Installing server": "Installing Ollama on Colab",
                    "load": "Loading and warming up the model on Colab",
                    "tunnel": "Opening tunnel",
                    "Checking tunnel": "Checking remote server",
                    "Connection lost. Checking model endpoint…": "Reconnecting to model",
                    "Colab tunnel unavailable. Reconnecting…": "Tunnel unavailable · reconnecting",
                }.get(note, note)
            )

    @contextmanager
    def status(self, label: str) -> Iterator[None]:
        self.progress("Reconnecting" if label == "Reconnecting" else "Running · " + label)
        yield

    @contextmanager
    def stream(self, quiet: bool) -> Iterator[Callable[[str], None]]:
        self.progress("Summarizing chat history" if quiet else "Thinking")

        def update(text: str) -> None:
            if not quiet:
                self.progress("Writing response")
                self.emit({"kind": "stream", "text": text})

        yield update

    def card(self, call: ToolCall, plan: Prepared) -> None:
        self.emit(
            {
                "kind": "card",
                "name": call.name,
                "args": json.dumps(call.arguments, ensure_ascii=False, indent=2),
                "diff": plan.diff,
                "outside": plan.outside,
            }
        )

    async def approve(self, name: str) -> tuple[str, str]:
        self.progress("Approval required")
        self.sequence += 1
        self.pending = asyncio.get_running_loop().create_future()
        self.emit({"kind": "approval", "id": self.sequence, "name": name})
        try:
            return await self.pending
        finally:
            self.pending = None

    def answer(self, data: Event) -> None:
        if self.pending and not self.pending.done() and data.get("id") == self.sequence:
            self.pending.set_result((data["choice"], data.get("feedback", "")))

    def result(self, result: ToolResult) -> None:
        self.emit({"kind": "result", "status": result.status, "output": result.output})


class Engine:
    def __init__(self, root: Path, cfg: Config, repo: Repository, ui: Display, source: str):
        self.root = root
        self.cfg = cfg
        self.repo = repo
        self.ui = ui
        self.source = source
        self.gpu_tracker = GpuAvailabilityTracker()
        self.manager = self.make_manager(cfg)
        self.agent: AgentLoop | None = None
        self.sid = ""
        self.local_models: list[str] = []
        self.query = ""

    def make_manager(self, cfg: Config) -> RuntimeManager:
        adapter = ColabCLI(cfg.colab)
        adapter.progress = self.ui.notify
        return RuntimeManager(cfg, self.repo, adapter, self.ui.notify, tracker=self.gpu_tracker)

    def snapshot(self) -> None:
        sessions = self.repo.sessions(self.root)
        if self.query:
            found = {s for s, _ in self.repo.search(self.query)}
            sessions = [
                s for s in sessions if s.id in found or self.query.casefold() in s.title.casefold()
            ]
        rows = self.repo.messages(self.sid) if self.sid else []
        machine = self.repo.runtime()
        state = self.manager.state
        self.ui.emit(
            {
                "kind": "state",
                "source": self.source,
                "workspace": str(self.root),
                "project": self.root.name,
                "model": self.cfg.server.model,
                "gpu": self.cfg.colab.gpu,
                "mode": self.cfg.agent.approval_mode,
                "ready": bool(state),
                "hardware": state.gpu if state and state.remote_id else "",
                "remote": machine.gpu if machine else "",
                "fallbackGpus": list(self.cfg.colab.fallback_gpus),
                "unavailable": self.gpu_tracker.snapshot(),
                "local": self.local_models,
                "sessions": [
                    {"id": s.id, "title": s.title, "date": s.updated_at}
                    for s in sessions
                    if s.count
                ],
                "sid": self.sid,
                "title": self.repo.session(self.sid).title if self.sid else "",
                "messages": [
                    {
                        "role": r.role,
                        "text": r.content,
                        "name": r.tool_name,
                        "calls": json.loads(r.tool_calls_json),
                    }
                    for r in rows
                ],
            }
        )

    async def configure(self, data: Event) -> None:
        source = data["source"]
        if source not in ("local", "google"):
            raise ValueError("Unknown environment")
        model = model_name(data["model"])
        if is_cloud_model(model) and (source != "local" or data.get("cloudConfirmed") is not True):
            raise ValueError("Select “This computer” and confirm access to Ollama Cloud.")
        cfg = self.cfg.model_copy(deep=True)
        cfg.endpoint = ""
        cfg.no_colab = source == "local"
        cfg.server.profile = "ollama"
        cfg.server.model = model
        cfg.colab = type(cfg.colab).model_validate({**cfg.colab.model_dump(), "gpu": data["gpu"]})
        if model.startswith("hf.co/"):
            self.ui.progress("Checking Hugging Face repository")
            await validate_hub(model)
        manager = self.make_manager(cfg)
        if cfg.managed:
            self.ui.progress("Looking for an available runtime")
        else:
            await prepare_local(cfg.server.port, model, self.ui.progress)
            self.local_models = await installed(cfg.server.port)
        try:
            await manager.ensure_ready()
            if not cfg.managed and self.repo.runtime():
                self.ui.progress("Stopping Google Colab runtime")
                await self.release()
        except BaseException:
            record = self.repo.runtime()
            old = self.manager.state
            if old and old.remote_id and (not record or record.remote_id != old.remote_id):
                self.manager.state = None
            raise
        self.manager = manager
        self.cfg = cfg
        self.source = source
        self.bind()

    def bind(self) -> None:
        self.agent = (
            AgentLoop(self.root, self.sid, self.manager, self.ui)
            if self.sid and self.manager.state
            else None
        )

    async def release(self) -> None:
        current = self.repo.runtime()
        if current:
            adapter = self.manager.adapter
            live = await adapter.list_runtimes()
            if any(vm.remote_id == current.remote_id for vm in live):
                await self.manager.stop()
            else:
                self.repo.mark(current.id, "expired")
                if self.manager.state and self.manager.state.remote_id:
                    self.manager.state = None

    async def handle(self, action: str, data: Event) -> str:
        if action == "init":
            self.ui.progress("Loading chat history and local models")
            try:
                self.local_models = await installed(self.cfg.server.port)
            except (httpx.HTTPError, ValueError, KeyError):
                self.local_models = []
        elif action == "configure":
            await self.configure(data)
            return "Model ready"
        elif action == "stop":
            self.ui.progress("Releasing Colab runtime")
            await self.release()
            self.bind()
            return "Colab runtime stopped"
        elif action == "workspace":
            root = Path(data["path"]).resolve(strict=True)
            if not root.is_dir():
                raise ValueError("Cannot open folder")
            self.root = root
            self.sid = self.query = ""
            self.bind()
        elif action == "search":
            self.query = data["query"].strip()
        elif action in ("new", "resume"):
            sid = data.get("sid", "") if action == "resume" else ""
            if sid and self.repo.session(sid).workspace_path != str(self.root):
                raise ValueError("Chat belongs to another workspace")
            self.sid = sid
            self.query = ""
            self.bind()
        elif action == "mode":
            self.cfg.agent = Agent.model_validate(
                {**self.cfg.agent.model_dump(), "approval_mode": data["mode"]}
            )
            self.bind()
        elif action == "export":
            path = export(self.repo, self.sid, data["format"], self.cfg.storage.export_dir)
            return f"Export saved to {path}"
        elif action == "chat":
            if not self.manager.state:
                raise ValueError("Choose a model to get started.")
            if not self.sid:
                self.sid = self.repo.create(
                    self.root, self.cfg.server.profile, self.cfg.server.model
                ).id
                self.bind()
            assert self.agent
            self.repo.update_model(self.sid, self.cfg.server.profile, self.cfg.server.model)
            await self.agent.turn(data["text"])
        elif action == "compact" and self.agent:
            return (
                "Chat history summarized" if await self.agent.compact(True) else "No summary needed"
            )
        else:
            raise ValueError("Action unavailable")
        return ""

    def clean_error(self, exc: Exception) -> str:
        if isinstance(exc, TimeoutError | httpx.TimeoutException):
            return "The server timed out. Retry or select a different model."
        message = str(exc) or type(exc).__name__
        for secret in [self.cfg.server.api_key, self.cfg.server.tunnel_key]:
            if secret:
                message = message.replace(secret, "••••")
        return re.sub(r"https://[\w-]+\.trycloudflare\.com", "[tunnel]", message)[-1200:]
