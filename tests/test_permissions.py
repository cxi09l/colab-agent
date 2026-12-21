from colab_agent.agent.permissions import Permissions


def test_modes() -> None:
    permissions = Permissions("ask")
    assert permissions.automatic("read_file")
    assert not permissions.automatic("write_file")
    assert not permissions.decide("write_file", "n")
    assert permissions.decide("write_file", "a")
    assert permissions.automatic("write_file") == "session"
    assert not permissions.automatic("write_file", True)
    assert Permissions("auto-edits").automatic("edit_file")
    assert not Permissions("auto-edits").automatic("run_local_shell")
    assert Permissions("yolo").automatic("run_colab_python")
