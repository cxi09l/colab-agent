import json
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from conftest import FakeColab, MockLLM

from colab_agent.agent.loop import AgentLoop
from colab_agent.config import Config
from colab_agent.llm.client import Client
from colab_agent.llm.types import Message, ModelInfo, ToolCall
from colab_agent.runtime.base import RuntimeState
from colab_agent.runtime.manager import RuntimeManager
from colab_agent.storage.repository import Repository
from colab_agent.ui.commands import route
from colab_agent.ui.renderer import Renderer
from colab_agent.ui.theme import console


async def setup(workspace: Path, repo: Repository, llm: MockLLM, adapter: FakeColab) -> AgentLoop:
    manager = RuntimeManager(Config(endpoint=llm.url + "/v1"), repo, adapter)
    await manager.ensure_ready()
    sid = repo.create(workspace, "custom", "m").id
    return AgentLoop(workspace, sid, manager, Renderer(False))


async def test_greeting_then_task(
    workspace: Path, repo: Repository, llm: MockLLM, adapter: FakeColab
) -> None:
    agent = await setup(workspace, repo, llm, adapter)
    repo.add(agent.sid, "assistant", '{"name":"run_local_shell"}')
    llm.responses.append(
        [
            {
                "content": "Hello!",
                "tool_calls": [{"function": {"name": "run_local_shell", "arguments": "{}"}}],
            }
        ]
    )
    assert await agent.turn("Hello! 👋") == "Hello!"
    assert "tools" not in llm.requests[0]
    assert "run_local_shell" not in str(llm.requests[0])
    assert not repo.logs(agent.sid)
    llm.reply("OK")
    await agent.turn("Hi, list the files")
    assert llm.requests[1]["tools"]


async def test_tool_turn(
    workspace: Path, repo: Repository, llm: MockLLM, adapter: FakeColab
) -> None:
    agent = await setup(workspace, repo, llm, adapter)
    agent.permissions.mode = "auto-edits"
    llm.responses.append(503)
    llm.call("write_file", path="a.py", content="print(1)")
    llm.reply("done")
    assert await agent.turn("write it") == "done"
    assert agent.usage == 25
    assert (workspace / "a.py").read_text() == "print(1)"
    assert repo.logs(agent.sid)[0].status == "ok"
    assert llm.requests[-1]["messages"][-1]["tool_call_id"] == "c1"


async def test_feedback(
    workspace: Path,
    repo: Repository,
    llm: MockLLM,
    adapter: FakeColab,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agent = await setup(workspace, repo, llm, adapter)
    monkeypatch.setattr(agent.ui, "approve", AsyncMock(return_value=("e", "keep it")))
    llm.responses.append(400)
    llm.reply(
        '<tool_call>{"name":"write_file","arguments":{"path":"x","content":"bad"}}</tool_call>'
    )
    llm.reply("fine")
    await agent.turn("try")
    assert not (workspace / "x").exists()
    assert repo.logs(agent.sid)[0].status == "denied"
    assert "keep it" in llm.requests[-1]["messages"][-1]["content"]
    assert "tools" not in llm.requests[-1]


async def test_remote(workspace: Path, repo: Repository, llm: MockLLM, adapter: FakeColab) -> None:
    agent = await setup(workspace, repo, llm, adapter)
    vm = await adapter.create_runtime("T4")
    agent.manager.state = RuntimeState(llm.url, "T4", vm.remote_id)
    agent.permissions.mode = "yolo"
    assert (
        "python output"
        in (await agent.execute(ToolCall("run_colab_python", {"code": "print(1)"}))).output
    )
    assert (
        "shell output"
        in (await agent.execute(ToolCall("run_colab_shell", {"command": "ls"}))).output
    )


async def test_tunnel_json(monkeypatch: pytest.MonkeyPatch) -> None:
    async def send(
        self: httpx.AsyncClient, request: httpx.Request, **kwargs: object
    ) -> httpx.Response:
        assert json.loads(request.content)["stream"] is False
        assert request.headers["authorization"] == "Bearer key"
        return httpx.Response(
            200,
            request=request,
            json={
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {"id": "a", "function": {"name": "list_files", "arguments": "{}"}}
                            ],
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    client = Client(ModelInfo("https://mock.trycloudflare.com", "m", "key"))
    events = [
        event async for event in client.stream([Message("user", "files")], [{"type": "function"}])
    ]
    assert events[-1].calls == [ToolCall("list_files", {}, "a")]


async def test_slash_commands(
    workspace: Path, repo: Repository, llm: MockLLM, adapter: FakeColab
) -> None:
    agent = await setup(workspace, repo, llm, adapter)
    out = console()
    sid = agent.sid
    for line in [
        "/mode auto-edits",
        "/model example",
        "/gpu cpu",
        "/profile custom",
        "/help",
        "/status",
        "/sessions",
    ]:
        assert await route(line, agent, out)
    assert agent.cfg.colab.gpu == "CPU" and agent.permissions.mode == "auto-edits"
    assert repo.session(sid).model == "example"
    await route("/new", agent, out)
    assert agent.sid != sid
    await route("/resume " + sid, agent, out)
    assert agent.sid == sid
    with pytest.raises(ValueError):
        await route("/mode wrong", agent, out)
    assert agent.cfg.agent.approval_mode == "auto-edits"
    assert not await route("/exit", agent, out)


async def test_compact_with_llm(
    workspace: Path, repo: Repository, llm: MockLLM, adapter: FakeColab
) -> None:
    agent = await setup(workspace, repo, llm, adapter)
    repo.add(agent.sid, "user", "Remember old.py")
    repo.add(agent.sid, "assistant", "Saved")
    agent.usage = 40000
    llm.reply("Keep old.py")
    llm.reply("OK")
    await agent.turn("continue")
    assert "tools" not in llm.requests[0]
    assert "Keep old.py" in llm.requests[1]["messages"][1]["content"]
    assert len(repo.messages(agent.sid)) == 5


async def test_reprovision_mid_conversation(
    workspace: Path, repo: Repository, adapter: FakeColab, monkeypatch: pytest.MonkeyPatch
) -> None:
    requests: list[list[dict[str, object]]] = []

    async def send(
        self: httpx.AsyncClient, request: httpx.Request, **kwargs: object
    ) -> httpx.Response:
        if request.method == "GET":
            assert request.url.path == "/api/tags"
            expired = bool(requests) and request.url.host.startswith("vm-1.")
            return httpx.Response(502 if expired else 200, request=request, json={})
        requests.append(json.loads(request.content)["messages"])
        if len(requests) == 2:
            return httpx.Response(502, request=request)
        answer = "initial" if len(requests) == 1 else "recovered"
        return httpx.Response(
            200, request=request, json={"choices": [{"message": {"content": answer}}]}
        )

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    cfg = Config()
    cfg.server.tunnel_key = "offline-test"
    manager = RuntimeManager(cfg, repo, adapter)
    await manager.ensure_ready()
    sid = repo.create(workspace, "ollama", manager.cfg.server.model).id
    agent = AgentLoop(workspace, sid, manager, Renderer(False))
    assert await agent.turn("before") == "initial"
    assert await agent.turn("after") == "recovered"
    assert requests[1] == requests[2]
    assert [row.content for row in repo.messages(sid)] == [
        "before",
        "initial",
        "after",
        "recovered",
    ]
    assert manager.state and manager.state.remote_id == "2"
    assert adapter.stopped == ["1"]
