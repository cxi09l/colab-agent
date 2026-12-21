from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


@dataclass(frozen=True)
class ToolSchema:
    name: str
    description: str
    arguments: type[Arguments]

    def wire(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.arguments.model_json_schema(),
            },
        }


@dataclass(frozen=True)
class ToolResult:
    output: str
    status: str = "ok"


@dataclass(frozen=True)
class Prepared:
    execute: Callable[[], Awaitable[ToolResult]]
    diff: str = ""
    outside: bool = False


class Tool(Protocol):
    def __call__(self, *args: Any, **kwargs: Any) -> Prepared: ...


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    note = "\n… [truncated]"
    return text[: max(0, limit - len(note))] + note[:limit]
