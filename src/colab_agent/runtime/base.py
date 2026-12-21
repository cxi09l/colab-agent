from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class AvailabilityStatus:
    available: bool
    detail: str


@dataclass(frozen=True)
class RuntimeInfo:
    remote_id: str
    gpu: str


@dataclass(frozen=True)
class ExecResult:
    stdout: str
    stderr: str = ""
    returncode: int = 0

    def checked(self) -> str:
        if self.returncode:
            raise RuntimeError((self.stderr or self.stdout or f"Exit {self.returncode}")[-1800:])
        return self.stdout


@dataclass(frozen=True)
class AccountUsage:
    balance: float
    consumption_rate_hourly: float | None = None
    assignments_count: int | None = None
    eligible_gpus: tuple[str, ...] | None = None
    ineligible_gpus: tuple[str, ...] | None = None


@dataclass(frozen=True)
class RuntimeState:
    url: str
    gpu: str
    remote_id: str = ""
    latency_ms: int = 0


class ColabAdapter(ABC):
    @abstractmethod
    async def check_available(self) -> AvailabilityStatus: ...
    @abstractmethod
    async def list_runtimes(self) -> list[RuntimeInfo]: ...
    async def account_usage(self) -> AccountUsage | None:
        return None

    @abstractmethod
    async def create_runtime(self, gpu: str) -> RuntimeInfo: ...
    @abstractmethod
    async def exec_script(self, runtime_id: str, script: str, timeout_s: int) -> ExecResult: ...
    @abstractmethod
    async def exec_python(self, runtime_id: str, code: str, timeout_s: int) -> ExecResult: ...
    @abstractmethod
    async def stop_runtime(self, runtime_id: str) -> None: ...
