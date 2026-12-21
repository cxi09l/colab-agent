import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from .models import MessageRecord, RuntimeRecord, SessionRecord, ToolLogRecord


class Repository:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        self.fts = bool(
            db.execute("SELECT 1 FROM sqlite_master WHERE name='messages_fts'").fetchone()
        )

    def create(self, workspace: Path, profile: str, model: str) -> SessionRecord:
        sid = uuid.uuid4().hex[:12]
        with self.db:
            self.db.execute(
                "INSERT INTO sessions(id,title,workspace_path,profile,model) VALUES(?,?,?,?,?)",
                (sid, "New session", str(workspace.resolve()), profile, model),
            )
        return self.session(sid)

    def sessions(self, workspace: Path | None = None) -> list[SessionRecord]:
        path = str(workspace.resolve()) if workspace else None
        rows = self.db.execute(
            """SELECT s.*, (SELECT count(*) FROM messages WHERE session_id=s.id) AS count
        FROM sessions s WHERE ? IS NULL OR workspace_path=? ORDER BY updated_at DESC,s.rowid DESC""",
            (path, path),
        )
        return [SessionRecord(**row) for row in rows]

    def session(self, sid: str) -> SessionRecord:
        row = self.db.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
        if not row:
            raise ValueError(f"Unknown session {sid}")
        return SessionRecord(**row)

    def delete(self, sid: str) -> None:
        with self.db:
            self.db.execute("DELETE FROM sessions WHERE id=?", (sid,))

    def update_model(self, sid: str, profile: str, model: str) -> None:
        with self.db:
            self.db.execute(
                "UPDATE sessions SET profile=?,model=? WHERE id=?", (profile, model, sid)
            )

    def add(
        self,
        sid: str,
        role: str,
        content: str,
        *,
        calls: list[dict[str, Any]] | None = None,
        call_id: str | None = None,
        name: str | None = None,
        tokens: int | None = None,
        boundary: int | None = None,
    ) -> int:
        raw = json.dumps(calls or [], ensure_ascii=False)
        with self.db:
            session = self.session(sid)
            meta = json.loads(session.metadata_json)
            title = session.title
            if role == "user" and title == "New session":
                title = " ".join(content.split())[:72] or title
            if boundary is not None:
                meta["through"] = boundary
            cur = self.db.execute(
                """INSERT INTO messages(session_id,role,content,tool_calls_json,
            tool_call_id,tool_name,token_estimate,is_compacted_summary) VALUES(?,?,?,?,?,?,?,?)""",
                (
                    sid,
                    role,
                    content,
                    raw,
                    call_id,
                    name,
                    tokens or (len(content) + len(raw) + 3) // 4,
                    int(boundary is not None),
                ),
            )
            self.db.execute(
                """UPDATE sessions SET title=?,metadata_json=?,
            updated_at=strftime('%Y-%m-%d %H:%M:%f','now') WHERE id=?""",
                (title, json.dumps(meta), sid),
            )
            assert cur.lastrowid is not None
            return cur.lastrowid

    def messages(self, sid: str, *, active: bool = False) -> list[MessageRecord]:
        through = json.loads(self.session(sid).metadata_json).get("through", 0) if active else 0
        rows = [
            MessageRecord(**row)
            for row in self.db.execute(
                "SELECT * FROM messages WHERE session_id=? AND id>? ORDER BY id", (sid, through)
            )
        ]
        if not active:
            return rows
        return [r for r in rows if r.is_compacted_summary][-1:] + [
            r for r in rows if not r.is_compacted_summary
        ]

    def log(
        self,
        sid: str,
        mid: int,
        name: str,
        args: dict[str, Any],
        result: str,
        approval: str,
        duration: int,
        status: str,
    ) -> None:
        with self.db:
            self.db.execute(
                """INSERT INTO tool_logs(session_id,message_id,tool_name,args_json,result_excerpt,
            approved_by,duration_ms,status) VALUES(?,?,?,?,?,?,?,?)""",
                (sid, mid, name, json.dumps(args), result[:1000], approval, duration, status),
            )

    def logs(self, sid: str) -> list[ToolLogRecord]:
        return [
            ToolLogRecord(**r)
            for r in self.db.execute(
                "SELECT * FROM tool_logs WHERE session_id=? ORDER BY id", (sid,)
            )
        ]

    def search(self, query: str) -> list[tuple[str, str]]:
        if not query.strip():
            raise ValueError("Enter a search term")
        if self.fts:
            matches = self.db.execute(
                """SELECT session_id,snippet(messages_fts,0,'«','»','…',18)
            FROM messages_fts JOIN messages m ON m.id=messages_fts.rowid
            WHERE messages_fts MATCH ? ORDER BY rank LIMIT 100""",
                ('"' + query.replace('"', '""') + '"',),
            )
            results = [(row[0], row[1]) for row in matches]
            if results:
                return results
        escaped = query.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        rows = self.db.execute(
            "SELECT session_id,content FROM messages WHERE content LIKE ? ESCAPE '!' ORDER BY id DESC LIMIT 100",
            ("%" + escaped + "%",),
        )
        out = []
        for sid, body in rows:
            start = body.lower().find(query.lower())
            end = start + len(query)
            out.append(
                (
                    sid,
                    body[max(0, start - 48) : start]
                    + "«"
                    + body[start:end]
                    + "»"
                    + body[end : end + 48],
                )
            )
        return out

    def runtime(self) -> RuntimeRecord | None:
        row = self.db.execute(
            "SELECT * FROM runtimes WHERE status='active' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return RuntimeRecord(**row) if row else None

    def save_runtime(
        self,
        remote_id: str,
        profile: str,
        model: str,
        gpu: str,
        url: str,
        port: int,
        signature: str,
    ) -> None:
        with self.db:
            self.db.execute(
                """INSERT INTO runtimes(adapter,remote_id,profile,model,gpu,tunnel_url,port,status,signature)
            VALUES('colab-cli',?,?,?,?,?,?,'active',?)""",
                (remote_id, profile, model, gpu, url, port, signature),
            )

    def mark(self, rid: int, status: str) -> None:
        with self.db:
            self.db.execute(
                "UPDATE runtimes SET status=?,last_seen_at=CURRENT_TIMESTAMP WHERE id=?",
                (status, rid),
            )
