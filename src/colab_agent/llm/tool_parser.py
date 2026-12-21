import json
import re
from typing import Any

from .types import ToolCall

BLOCK = re.compile(
    r"<tool_call>\s*(.*?)\s*</tool_call>|```json[ \t]*\r?\n(.*?)```", re.DOTALL | re.IGNORECASE
)


def parse_json(raw: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        # Only remove trailing commas outside strings. Never evaluate code.
        fixed = re.sub(
            r'"(?:[^"\\]|\\.)*"|,\s*(?=[}\]])', lambda m: m[0] if m[0].startswith('"') else "", raw
        )
        return json.loads(fixed)


def validated(data: Any) -> ToolCall:
    if not isinstance(data, dict):
        raise TypeError("Expected a JSON tool object")
    fn = data.get("function", data)
    if not isinstance(fn, dict):
        raise TypeError("Invalid function object")
    name = fn.get("name")
    args = fn.get("arguments")
    if isinstance(args, str):
        args = parse_json(args)
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name)
        or not isinstance(args, dict)
    ):
        raise ValueError("Invalid tool name or arguments")
    if isinstance(data.get("id"), str) and data["id"]:
        return ToolCall(name, args, data["id"])
    return ToolCall(name, args)


def fallback(text: str) -> list[ToolCall]:
    calls = []
    for match in BLOCK.finditer(text):
        try:
            value = parse_json(match[1] or match[2] or "")
            if isinstance(value, dict) and "tool_calls" in value:
                value = value["tool_calls"]
            calls.extend(
                [validated(item) for item in (value if isinstance(value, list) else [value])]
            )
        except (ValueError, TypeError):
            continue
    return calls


class CallBuffer:
    def __init__(self) -> None:
        self.parts: dict[int, dict[str, str]] = {}

    def feed(self, deltas: list[dict[str, Any]]) -> None:
        for i, delta in enumerate(deltas):
            part = self.parts.setdefault(
                delta.get("index", i), {"name": "", "arguments": "", "id": ""}
            )
            fn = delta.get("function") or {}
            part["id"] += delta.get("id") or ""
            part["name"] += fn.get("name") or ""
            args = fn.get("arguments")
            if args is not None:
                part["arguments"] += args if isinstance(args, str) else json.dumps(args)

    def finish(self) -> list[ToolCall]:
        return [validated(self.parts[i]) for i in sorted(self.parts)]
