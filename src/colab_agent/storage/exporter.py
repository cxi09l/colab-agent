import json
from dataclasses import asdict
from pathlib import Path

from .repository import Repository


def export(
    repo: Repository, sid: str, fmt: str, directory: Path, output: Path | None = None
) -> Path:
    session = repo.session(sid)
    rows = repo.messages(sid)
    if fmt == "json":
        text = json.dumps(
            {
                "session": asdict(session),
                "messages": [asdict(r) for r in rows],
                "tool_logs": [asdict(log) for log in repo.logs(sid)],
            },
            ensure_ascii=False,
            indent=2,
        )
    elif fmt == "md":
        parts = [f"# {session.title}", f"{sid} · {session.workspace_path} · {session.model}"]
        for r in rows:
            parts.extend([f"## {r.tool_name or r.role} · {r.created_at}", r.content])
            if r.tool_calls_json != "[]":
                parts.append(f"```json\n{r.tool_calls_json}\n```")
        text = "\n\n".join(parts)
    else:
        raise ValueError("Choose md or json")
    path = (output or directory / f"{sid}.{fmt}").expanduser()
    path.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
    path.write_text(text + "\n", encoding="utf-8")
    return path
