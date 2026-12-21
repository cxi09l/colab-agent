from pathlib import Path

import pytest

from colab_agent.agent.prompts import inject
from colab_agent.agent.tools.files import Files


async def test_files(workspace: Path) -> None:
    files = Files(workspace, 500)
    plan = files.write_file("a/x.txt", "alpha\nbeta\n")
    assert "+alpha" in plan.diff
    await plan.execute()
    edit = files.edit_file("a/x.txt", "beta", "gamma")
    assert "-beta" in edit.diff and "+gamma" in edit.diff
    await edit.execute()
    assert (await files.read_file("a/x.txt", 2).execute()).output == "2: gamma\n"
    assert "gamma" in inject("check @a/x.txt", workspace, 500)
    assert "gamma" in (await files.grep_files("g.mm.", glob="*.txt").execute()).output
    (workspace / ".gitignore").write_text("*.txt")
    assert "x.txt" not in (await files.list_files().execute()).output
    with pytest.raises(ValueError):
        files.edit_file("a/x.txt", "a", "b")
    with pytest.raises(ValueError):
        await edit.execute()


async def test_boundary(workspace: Path) -> None:
    files = Files(workspace, 200)
    assert files.write_file("../outside", "bad").outside
    with pytest.raises(ValueError):
        await files.read_file("../outside").execute()
    with pytest.raises(ValueError):
        inject("@../outside", workspace, 100)
