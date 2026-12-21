from __future__ import annotations

import asyncio
import importlib
import os
import queue
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Any

from ..config import load_config
from ..runtime.colab_cli import AllocationUnavailable, ColabCLI
from ..storage.db import connect
from ..storage.repository import Repository
from .engine import Display, Engine, Event


def document() -> str:
    folder = Path(__file__).parent
    template = (folder / "index.html").read_text(encoding="utf-8")
    return template.replace(
        "/*style*/", (folder / "style.css").read_text(encoding="utf-8")
    ).replace("/*script*/", (folder / "app.js").read_text(encoding="utf-8"))


class Bridge:
    """Keep SQLite and all agent operations on a single asyncio thread."""

    def __init__(self, source: str):
        self._out: queue.SimpleQueue[Event] = queue.SimpleQueue()
        self._loop = asyncio.new_event_loop()
        self._task: asyncio.Task[None] | None = None
        self._balance_task: asyncio.Task[None] | None = None
        self._ui = Display(self._out.put)
        self._source = source
        self._action = ""
        self._can_close = False
        self._window: Any = None

    def _run(self) -> None:
        asyncio.set_event_loop(self._loop)
        try:
            root = Path.cwd().resolve()
            cfg = load_config(root)
            if cfg.agent.approval_mode == "yolo":
                cfg.agent.approval_mode = "ask"
            db = connect(cfg.storage.db_path)
            try:
                self._engine = Engine(root, cfg, Repository(db), self._ui, self._source)
                self._submit("init", {})
                self._loop.run_forever()
            finally:
                if self._balance_task and not self._balance_task.done():
                    self._balance_task.cancel()
                    self._loop.run_until_complete(
                        asyncio.gather(self._balance_task, return_exceptions=True)
                    )
                db.close()
        except Exception as exc:  # noqa: BLE001 - report startup failures in the window
            self._out.put({"kind": "fatal", "label": str(exc)})
        finally:
            self._loop.close()

    def poll(self) -> list[Event]:
        events: list[Event] = []
        while len(events) < 150:
            try:
                event = self._out.get_nowait()
            except queue.Empty:
                break
            if (
                events
                and events[-1]["kind"] == event["kind"]
                and event["kind"] in ("progress", "stream")
            ):
                events[-1] = event
            else:
                events.append(event)
        return events

    def send(self, action: str, data: Event) -> None:
        if action == "close" and self._loop.is_closed():
            self._can_close = True
            self._window.destroy()
            return
        self._loop.call_soon_threadsafe(self._submit, action, data)

    async def _read_balance(self) -> None:
        self._out.put({"kind": "balanceLoading"})
        try:
            # Automatic refresh must never run a program chosen by a project file.
            personal = load_config(None).colab
            active = self._engine.cfg.colab
            if (personal.colab_cli_path, personal.wsl_distro) != (
                active.colab_cli_path,
                active.wsl_distro,
            ):
                raise ValueError("Project-specific Colab settings")
            cli = ColabCLI(personal)
            usage = await cli.account_usage()
            try:
                runtimes = await cli.list_runtimes()
            except (RuntimeError, ValueError, OSError):
                runtimes = None
        except (RuntimeError, ValueError, OSError):
            # Never display raw CLI errors here: they can contain an OAuth URL.
            self._out.put({"kind": "balance", "units": None})
        else:
            self._out.put({"kind": "balance", "units": usage.balance})
            if (
                usage.eligible_gpus is not None
                or usage.ineligible_gpus is not None
                or runtimes is not None
            ):
                self._out.put(
                    {
                        "kind": "gpuEligibility",
                        "eligible": (
                            list(usage.eligible_gpus) if usage.eligible_gpus is not None else None
                        ),
                        "ineligible": (
                            list(usage.ineligible_gpus)
                            if usage.ineligible_gpus is not None
                            else None
                        ),
                        "rate": usage.consumption_rate_hourly,
                        "assignments": usage.assignments_count,
                        "sessions": (
                            [{"id": r.remote_id, "gpu": r.gpu} for r in runtimes]
                            if runtimes is not None
                            else None
                        ),
                    }
                )

    def _refresh_balance(self) -> None:
        if self._balance_task is None or self._balance_task.done():
            self._balance_task = self._loop.create_task(self._read_balance())

    def _submit(self, action: str, data: Event) -> None:
        if action == "balance":
            self._refresh_balance()
        elif action == "open_colab":
            if not webbrowser.open("https://colab.research.google.com/"):
                self._out.put(
                    {
                        "kind": "notice",
                        "label": "Open https://colab.research.google.com/ in your browser.",
                    }
                )
        elif action == "answer":
            self._ui.answer(data)
        elif action == "cancel":
            if self._task and self._action in ("chat", "compact", "configure"):
                self._task.cancel()
        elif self._task and not self._task.done():
            self._out.put({"kind": "notice", "label": "Another request is in progress."})
        elif action == "close":
            self._can_close = True
            self._window.destroy()
        else:
            self._action = action
            self._task = self._loop.create_task(self._perform(action, data))

    async def _perform(self, action: str, data: Event) -> None:
        message = ""
        error = False
        cancelled = False
        allocation = None
        self._ui.last = None
        try:
            if action == "init":
                self._refresh_balance()
            if action == "workspace":
                view = importlib.import_module("webview")
                paths = await asyncio.to_thread(
                    self._window.create_file_dialog,
                    view.FileDialog.FOLDER,
                    directory=str(self._engine.root),
                )
                if not paths:
                    return
                data = {"path": paths[0]}
            message = await self._engine.handle(action, data)
        except AllocationUnavailable as exc:
            error = True
            message = str(exc)
            allocation = {
                "gpu": exc.gpu,
                "status": exc.status,
                "tried": [{"gpu": gpu, "status": code} for gpu, code in exc.tried],
            }
        except asyncio.CancelledError:
            cancelled = True
            message = "Request cancelled"
        except Exception as exc:  # noqa: BLE001 - always release the UI on a failed request
            error = True
            message = self._engine.clean_error(exc)
        finally:
            if action in ("configure", "stop"):
                self._refresh_balance()
            try:
                self._engine.snapshot()
            except Exception as exc:  # noqa: BLE001 - an unreadable history must not freeze the window
                error = True
                message = self._engine.clean_error(exc)
            self._out.put(
                {
                    "kind": "done",
                    "action": action,
                    "allocation": allocation,
                    "error": error,
                    "label": message,
                    "cancelled": cancelled,
                }
            )

    def _closing(self) -> bool:
        if self._can_close or self._loop.is_closed():
            return True
        self._out.put({"kind": "closing"})
        return False


def main() -> None:
    if sys.platform == "win32":
        # Keep the application separate from terminal icons in the Windows taskbar.
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ColabAgent.Desktop")
    view = importlib.import_module("webview")
    bridge = Bridge("google" if "--google" in sys.argv else "local")
    view.settings["ALLOW_FILE_URLS"] = False
    view.settings["ALLOW_DOWNLOADS"] = False
    window = view.create_window(
        "Colab Agent",
        html=document(),
        js_api=bridge,
        width=1220,
        height=820,
        min_size=(820, 610),
        background_color="#161719",
    )
    bridge._window = window
    window.events.closing += bridge._closing
    worker = threading.Thread(target=bridge._run, daemon=True)
    worker.start()
    try:
        view.start(
            gui="edgechromium" if os.name == "nt" else None,
            private_mode=True,
            icon=str(Path(__file__).with_name("agent.ico")) if os.name == "nt" else None,
        )
    finally:
        if not bridge._loop.is_closed():
            bridge._loop.call_soon_threadsafe(bridge._loop.stop)
        worker.join(timeout=3)


if __name__ == "__main__":
    main()
