import asyncio
import hashlib
import time
from collections.abc import Callable

import httpx

from ..config import Config
from ..storage.repository import Repository
from .base import ColabAdapter, RuntimeState
from .profiles import bootstrap, health_path
from .tunnel import parse_ready


class RuntimeManager:
    def __init__(
        self,
        cfg: Config,
        repo: Repository,
        adapter: ColabAdapter,
        notify: Callable[[str], None] = print,
    ):
        self.cfg = cfg
        self.repo = repo
        self.adapter = adapter
        self.notify = notify
        self.state: RuntimeState | None = None

    async def owns_runtime(self, remote_id: str) -> bool:
        """Only trust sessions returned by the currently authenticated CLI."""
        return any(vm.remote_id == remote_id for vm in await self.adapter.list_runtimes())

    async def verify_session(self, remote_id: str) -> None:
        if remote_id and not await self.owns_runtime(remote_id):
            self.state = None
            raise RuntimeError(
                "This runtime is missing from the current Colab account. "
                "Check 'colab sessions' and reconnect before continuing."
            )

    async def healthcheck(self, url: str) -> int | None:
        start = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                headers = {"Authorization": "Bearer " + self.cfg.bearer} if self.cfg.bearer else {}
                response = await client.get(url + health_path(self.cfg.server), headers=headers)
                if response.is_success:
                    return round(1000 * (time.monotonic() - start))
        except httpx.HTTPError:
            return None
        return None

    async def ensure_ready(self) -> RuntimeState:
        cfg = self.cfg
        if not cfg.managed:
            self.state = RuntimeState(
                cfg.endpoint or f"http://127.0.0.1:{cfg.server.port}", "external"
            )
            return self.state
        if cfg.server.profile == "ollama" and cfg.bearer in ("", "colab-local"):
            raise ValueError(
                "Run colab-agent init or set server.tunnel_key in your personal config "
                "before starting Colab."
            )
        script = bootstrap(cfg)
        signature = hashlib.sha256((cfg.colab.gpu + script).encode()).hexdigest()
        previous = self.repo.runtime()
        if previous and not await self.owns_runtime(previous.remote_id):
            self.repo.mark(previous.id, "expired")
            self.state = None
            previous = None
        if previous and previous.signature == signature:
            latency = await self.healthcheck(previous.tunnel_url)
            if latency is not None:
                self.repo.mark(previous.id, "active")
                self.state = RuntimeState(
                    previous.tunnel_url, previous.gpu, previous.remote_id, latency
                )
                return self.state
            self.notify("Colab tunnel unavailable. Reconnecting…")
        self.notify("Checking Colab access")
        available = await self.adapter.check_available()
        if not available.available:
            raise RuntimeError(available.detail)
        if previous:
            self.notify("Replacing the previous managed runtime.")
            await self.stop()
        self.state = None
        self.notify(f"Starting {cfg.colab.gpu} · {cfg.server.profile} · {cfg.server.model}")
        # An interrupted allocation can still succeed remotely. Keep its ID so
        # cancellation can release that machine before returning to the UI.
        allocation = asyncio.create_task(self.adapter.create_runtime(cfg.colab.gpu))
        try:
            vm = await asyncio.shield(allocation)
        except asyncio.CancelledError:
            self.notify("Cancelling allocation")
            vm = await allocation
            await self.adapter.stop_runtime(vm.remote_id)
            raise
        timeout = cfg.colab.health_timeout_s
        try:
            self.notify("Installing server")
            result = await self.adapter.exec_python(vm.remote_id, script, max(1800, timeout * 3))
            data = parse_ready(result.checked())
            if (data["profile"], data["model"], data["port"]) != (
                cfg.server.profile,
                cfg.server.model,
                cfg.server.port,
            ):
                raise ValueError("Unexpected server configuration in readiness marker")
            url = data["tunnel_url"]
            self.notify("Checking tunnel")
            async with asyncio.timeout(timeout):
                while (latency := await self.healthcheck(url)) is None:
                    await asyncio.sleep(2)
            self.repo.save_runtime(
                vm.remote_id,
                data["profile"],
                data["model"],
                data["gpu"],
                url,
                data["port"],
                signature,
            )
            self.state = RuntimeState(url, data["gpu"], vm.remote_id, latency)
            return self.state
        except BaseException:
            try:
                await self.adapter.stop_runtime(vm.remote_id)
            except (OSError, RuntimeError) as exc:
                self.notify(f"Cleanup failed ({exc}). Run colab stop -s {vm.remote_id}")
            raise

    async def ensure_healthy_or_reconnect(self) -> RuntimeState:
        self.notify("Connection lost. Checking model endpoint…")
        return await self.ensure_ready()

    async def stop(self) -> None:
        current = self.repo.runtime()
        if current:
            await self.verify_session(current.remote_id)
            await self.adapter.stop_runtime(current.remote_id)
            self.repo.mark(current.id, "stopped")
        self.state = None

    async def restart(self) -> RuntimeState:
        if not self.cfg.managed:
            raise ValueError("Choose managed Colab mode to restart a VM")
        await self.stop()
        return await self.ensure_ready()
