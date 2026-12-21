import json
from pathlib import Path

from colab_agent.storage.exporter import export
from colab_agent.storage.repository import Repository


def test_exports(repo: Repository, workspace: Path) -> None:
    sid = repo.create(workspace, "ollama", "m").id
    repo.add(sid, "user", "héllo")
    assert "héllo" in export(repo, sid, "md", workspace).read_text(encoding="utf-8")
    assert (
        json.loads(export(repo, sid, "json", workspace).read_bytes())["messages"][0]["role"]
        == "user"
    )
