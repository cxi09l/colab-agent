import json
from collections.abc import Awaitable, Callable

from ..storage.models import MessageRecord
from ..storage.repository import Repository
from .types import Message


def estimate(text: str) -> int:
    return max(1, (len(text) + 3) // 4)


def history(rows: list[MessageRecord]) -> list[Message]:
    messages = []
    completed = {row.tool_call_id for row in rows if row.tool_call_id}
    for r in rows:
        calls = [c for c in json.loads(r.tool_calls_json) if c["id"] in completed]
        if r.role == "assistant" and not (calls or r.content):
            continue
        messages.append(Message(r.role, r.content, calls, r.tool_call_id))
    return messages


async def compact(
    repo: Repository,
    sid: str,
    window: int,
    threshold: float,
    summarize: Callable[[str], Awaitable[str]],
    *,
    force: bool = False,
    usage: int = 0,
) -> bool:
    rows = repo.messages(sid, active=True)
    total = max(usage, sum(row.token_estimate + 5 for row in rows))
    if not force and total < window * threshold:
        return False
    # Keep a complete recent turn whenever possible. A tool response and its
    # parent request must never be split across a summary boundary.
    starts = [i for i, r in enumerate(rows) if r.role == "user"]
    cut = starts[-1] if starts else 0
    if cut == 0 or sum(r.token_estimate for r in rows[cut:]) > window * threshold:
        cut = len(rows) - (1 if rows and rows[-1].role == "user" else 0)
    older = rows[:cut]
    if not any(not r.is_compacted_summary for r in older):
        return False
    text = "\n".join(f"{r.role}: {r.content} {r.tool_calls_json}" for r in older)
    size = max(128, window * 2)
    summary = ""
    for pos in range(0, len(text), size):
        summary = await summarize(summary[-window:] + "\n" + text[pos : pos + size])
        if not summary.strip():
            raise ValueError("Empty summary")
    repo.add(sid, "system", "Conversation summary:\n" + summary, boundary=max(r.id for r in older))
    return True
