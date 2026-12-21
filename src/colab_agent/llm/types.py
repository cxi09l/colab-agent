import json
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any]
    id: str = field(default_factory=lambda: "call_" + uuid4().hex[:16])

    def wire(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": "function",
            "function": {
                "name": self.name,
                "arguments": json.dumps(self.arguments, ensure_ascii=False),
            },
        }


@dataclass(frozen=True)
class Message:
    role: str
    content: str
    calls: list[dict[str, Any]] = field(default_factory=list)
    call_id: str | None = None

    def wire(self) -> dict[str, Any]:
        msg: dict[str, Any] = {"role": self.role, "content": self.content}
        if self.calls:
            msg["tool_calls"] = self.calls
        if self.call_id:
            msg["tool_call_id"] = self.call_id
        return msg


@dataclass(frozen=True)
class StreamEvent:
    text: str = ""
    calls: list[ToolCall] = field(default_factory=list)
    usage: int = 0
    completion_tokens: int = 0


@dataclass(frozen=True)
class ModelInfo:
    url: str
    model: str
    api_key: str = field(repr=False)
    temperature: float = 0.2
