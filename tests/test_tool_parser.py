import pytest

from colab_agent.llm.tool_parser import CallBuffer, fallback


def test_fragments() -> None:
    buf = CallBuffer()
    buf.feed(
        [
            {"index": 0, "id": "a", "function": {"name": "read_", "arguments": '{"pa'}},
            {"index": 1, "function": {"name": "other", "arguments": {}}},
        ]
    )
    buf.feed([{"index": 0, "function": {"name": "file", "arguments": 'th":"x"}'}}])
    first, second = buf.finish()
    assert first.id == "a" and first.name == "read_file" and first.arguments == {"path": "x"}
    assert second.name == "other"


@pytest.mark.parametrize(
    "text",
    [
        '<tool_call>{"name":"x","arguments":{"a":1,},}</tool_call>',
        '```json\n{"name":"x","arguments":{"a":1}}\n```',
    ],
)
def test_fallback(text: str) -> None:
    assert fallback(text)[0].arguments == {"a": 1}
    assert not fallback('<tool_call>{"name":"bad","arguments":"oops"}</tool_call>')
    assert not fallback('```json\n{"example": true}\n```')
