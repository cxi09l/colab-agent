from pathlib import Path

from colab_agent.llm.compaction import compact, estimate, history
from colab_agent.storage.repository import Repository


async def test_compact(repo: Repository, workspace: Path) -> None:
    async def summarize(text: str) -> str:
        assert "app.py" in text
        return "keep app.py"

    sid = repo.create(workspace, "custom", "m").id
    repo.add(sid, "user", "edit app.py")
    repo.add(sid, "assistant", "done")
    repo.add(sid, "user", "continue")
    assert estimate("abcde") == 2
    assert not await compact(repo, sid, 500, 0.8, summarize)
    assert await compact(repo, sid, 500, 0.8, summarize, usage=450)
    messages = history(repo.messages(sid, active=True))
    assert len(messages) == 2 and "app.py" in messages[0].content
    assert len(repo.messages(sid)) == 4
