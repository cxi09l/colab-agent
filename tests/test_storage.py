from contextlib import closing
from pathlib import Path

import pytest

from colab_agent.storage.db import connect
from colab_agent.storage.repository import Repository


@pytest.mark.parametrize("fts", [True, False])
def test_search(workspace: Path, fts: bool) -> None:
    path = workspace / "state.db"
    with closing(connect(path, fts=fts)) as db:
        repo = Repository(db)
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        sid = repo.create(workspace, "custom", "xyz").id
        repo.add(sid, "user", "hello  world")
        repo.add(sid, "assistant", "one")
        assert repo.sessions(workspace)[0].count == 2
        assert repo.session(sid).title == "hello world"
        assert repo.search("hello") == [(sid, "«hello»  world")]
        assert not repo.search("%")
    with closing(connect(path)) as db:
        repo = Repository(db)
        assert repo.search("hello")
        repo.delete(sid)
        assert not repo.search("hello")


def test_boundary(repo: Repository, workspace: Path) -> None:
    sid = repo.create(workspace, "custom", "m").id
    first = repo.add(sid, "user", "original")
    repo.add(sid, "user", "recent")
    repo.add(sid, "system", "summary", boundary=first)
    assert [r.content for r in repo.messages(sid, active=True)] == ["summary", "recent"]
    assert len(repo.messages(sid)) == 3
