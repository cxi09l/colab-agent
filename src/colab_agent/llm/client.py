import json
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlsplit

import httpx

from .tool_parser import CallBuffer, fallback
from .types import Message, ModelInfo, StreamEvent


async def packets(response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    if "application/json" in response.headers.get("content-type", ""):
        yield json.loads(await response.aread())
        return
    done = False
    async for line in response.aiter_lines():
        if line.startswith("data:"):
            value = line[5:].strip()
            if value == "[DONE]":
                return
            if value:
                data = json.loads(value)
                done = done or any(c.get("finish_reason") for c in data.get("choices", []))
                yield data
    if not done:
        raise httpx.RemoteProtocolError("Incomplete event stream")


class Client:
    def __init__(self, info: ModelInfo):
        self.info = info
        self.native = True

    async def stream(
        self, messages: list[Message], tools: list[dict[str, Any]] | None = None
    ) -> AsyncIterator[StreamEvent]:
        info = self.info
        root = info.url.rstrip("/")
        url = root + ("/chat/completions" if root.endswith("/v1") else "/v1/chat/completions")
        streaming = not (urlsplit(root).hostname or "").endswith(".trycloudflare.com")
        headers = {"Authorization": "Bearer " + info.api_key} if info.api_key else {}
        async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=15)) as http:
            while True:
                body: dict[str, Any] = {
                    "model": info.model,
                    "messages": [m.wire() for m in messages],
                    "temperature": info.temperature,
                    "stream": streaming,
                }
                if tools and self.native:
                    body["tools"] = tools
                elif tools:
                    body["messages"] = [
                        {
                            "role": "system",
                            "content": 'Call tools via <tool_call>{"name":..., "arguments":{...}}</tool_call>. Available: '
                            + json.dumps(tools),
                        }
                    ]
                    for m in messages:
                        if m.call_id:
                            body["messages"].append(
                                {"role": "user", "content": "Tool result: " + m.content}
                            )
                        elif m.calls:
                            body["messages"].append(
                                {"role": "assistant", "content": m.content or json.dumps(m.calls)}
                            )
                        else:
                            body["messages"].append(m.wire())
                async with http.stream("POST", url, json=body, headers=headers) as response:
                    if (
                        response.status_code in (400, 422)
                        and "tools" in body
                        and b"tool" in (await response.aread()).lower()
                    ):
                        self.native = False
                        continue
                    response.raise_for_status()
                    buffer = CallBuffer()
                    text = ""
                    total = completion = 0
                    async for packet in packets(response):
                        if "error" in packet:
                            raise RuntimeError(str(packet["error"])[:500])
                        usage = packet.get("usage") or {}
                        total = usage.get("total_tokens") or total
                        completion = usage.get("completion_tokens") or completion
                        for choice in packet.get("choices", []):
                            delta = choice.get("delta") or choice.get("message") or {}
                            if tools:
                                buffer.feed(delta.get("tool_calls") or [])
                            chunk = delta.get("content") or ""
                            if chunk:
                                text += chunk
                                yield StreamEvent(text=chunk)
                    calls = buffer.finish() or (fallback(text) if tools else [])
                    if not text and not calls:
                        raise ValueError("Empty model response")
                    yield StreamEvent(calls=calls, usage=total, completion_tokens=completion)
                    return
