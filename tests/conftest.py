import json
import os
import socket
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import Any

import pytest

from colab_agent.runtime.base import AvailabilityStatus, ColabAdapter, ExecResult, RuntimeInfo
from colab_agent.storage.db import connect
from colab_agent.storage.repository import Repository


@pytest.fixture(autouse=True)
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("NO_PROXY", "*")
    original = socket.getaddrinfo

    def offline(host: str | bytes | None, *args: Any, **kwargs: Any) -> Any:
        if host not in ("localhost", "127.0.0.1", "::1", b"localhost", b"127.0.0.1", b"::1", None):
            raise AssertionError(f"Unexpected DNS lookup: {host!r}")
        return original(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", offline)
    for key in list(os.environ):
        if key.startswith("COLAB_AGENT_"):
            monkeypatch.delenv(key)
    for var in ["HOME", "USERPROFILE"]:
        monkeypatch.setenv(var, str(tmp_path))
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    return project


@pytest.fixture
def repo(workspace: Path) -> Iterator[Repository]:
    db = connect(workspace.parent / "state.db")
    try:
        yield Repository(db)
    finally:
        db.close()


class FakeColab(ColabAdapter):
    def __init__(self) -> None:
        self.created = 0
        self.stopped: list[str] = []
        self.broken = False

    async def check_available(self) -> AvailabilityStatus:
        return AvailabilityStatus(True, "test")

    async def list_runtimes(self) -> list[RuntimeInfo]:
        return [RuntimeInfo(str(self.created), "T4")]

    async def create_runtime(self, gpu: str) -> RuntimeInfo:
        self.created += 1
        return RuntimeInfo(str(self.created), gpu)

    async def exec_python(self, runtime_id: str, code: str, timeout_s: int) -> ExecResult:
        if self.broken:
            return ExecResult("", "failed", 1)
        if "COLAB_AGENT_READY" not in code:
            return ExecResult("python output")
        return ExecResult(
            "COLAB_AGENT_READY::"
            + json.dumps(
                {
                    "tunnel_url": f"https://vm-{runtime_id}.trycloudflare.com",
                    "gpu": "Tesla T4",
                    "model": "qwen2.5-coder:7b",
                    "profile": "ollama",
                    "port": 11434,
                }
            )
        )

    async def exec_script(self, runtime_id: str, script: str, timeout_s: int) -> ExecResult:
        return ExecResult("shell output")

    async def stop_runtime(self, runtime_id: str) -> None:
        self.stopped.append(runtime_id)


@pytest.fixture
def adapter() -> FakeColab:
    return FakeColab()


class MockLLM:
    def __init__(self) -> None:
        self.url = ""
        self.requests: list[dict[str, Any]] = []
        self.responses: list[list[dict[str, Any]] | int] = []

    def reply(self, text: str) -> None:
        self.responses.append([{"content": text[:2]}, {"content": text[2:]}])

    def call(self, name: str, **kwargs: Any) -> None:
        raw = json.dumps(kwargs)
        self.responses.append(
            [
                {
                    "tool_calls": [
                        {"id": "c1", "index": 0, "function": {"name": name, "arguments": raw[:3]}}
                    ]
                },
                {"tool_calls": [{"index": 0, "function": {"arguments": raw[3:]}}]},
            ]
        )


@pytest.fixture
def llm() -> Iterator[MockLLM]:
    mock = MockLLM()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            assert self.path == "/v1/chat/completions"
            mock.requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            response = mock.responses.pop(0)
            if isinstance(response, int):
                self.send_error(response, "tools unavailable")
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for chunk in response:
                raw = json.dumps({"choices": [{"delta": chunk}]})
                self.wfile.write(f"data: {raw}\n\n".encode())
                self.wfile.flush()
            self.wfile.write(
                b'data: {"choices":[],"usage":{"total_tokens":25,"completion_tokens":3}}\n\ndata: [DONE]\n\n'
            )

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        mock.url = f"http://127.0.0.1:{server.server_port}"
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield mock
        finally:
            server.shutdown()
            thread.join()
