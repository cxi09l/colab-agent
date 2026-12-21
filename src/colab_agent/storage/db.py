import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS sessions(
 id TEXT PRIMARY KEY,title TEXT NOT NULL,workspace_path TEXT NOT NULL,profile TEXT,model TEXT,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP,updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
 metadata_json TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS messages(
 id INTEGER PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions ON DELETE CASCADE,
 role TEXT NOT NULL,content TEXT NOT NULL,tool_calls_json TEXT DEFAULT '[]',tool_call_id TEXT,
 tool_name TEXT,token_estimate INTEGER,is_compacted_summary INTEGER DEFAULT 0,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS by_session ON messages(session_id,id);
CREATE TABLE IF NOT EXISTS tool_logs(
 id INTEGER PRIMARY KEY,session_id TEXT REFERENCES sessions ON DELETE CASCADE,
 message_id INTEGER REFERENCES messages ON DELETE CASCADE,tool_name TEXT,args_json TEXT,
 result_excerpt TEXT,approved_by TEXT,duration_ms INTEGER,status TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS runtimes(
 id INTEGER PRIMARY KEY,adapter TEXT,remote_id TEXT,profile TEXT,model TEXT,gpu TEXT,
 tunnel_url TEXT,port INTEGER,status TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP,
 last_seen_at TEXT DEFAULT CURRENT_TIMESTAMP,signature TEXT);
INSERT OR IGNORE INTO schema_migrations(version) VALUES(1);
"""
FTS = """
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(content,content='messages',content_rowid='id');
CREATE TRIGGER IF NOT EXISTS messages_insert AFTER INSERT ON messages BEGIN
 INSERT INTO messages_fts(rowid,content) VALUES(new.id,new.content);
END;
CREATE TRIGGER IF NOT EXISTS messages_delete AFTER DELETE ON messages BEGIN
 INSERT INTO messages_fts(messages_fts,rowid,content) VALUES('delete',old.id,old.content);
END;
CREATE TRIGGER IF NOT EXISTS messages_update AFTER UPDATE OF content ON messages BEGIN
 INSERT INTO messages_fts(messages_fts,rowid,content) VALUES('delete',old.id,old.content);
 INSERT INTO messages_fts(rowid,content) VALUES(new.id,new.content);
END;
INSERT INTO messages_fts(messages_fts) VALUES('rebuild');
INSERT OR IGNORE INTO schema_migrations(version) VALUES(2);
"""


def connect(path: Path, *, fts: bool = True) -> sqlite3.Connection:
    path = path.expanduser()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript("BEGIN IMMEDIATE;" + SCHEMA + "COMMIT;")
    if fts and not db.execute("SELECT 1 FROM schema_migrations WHERE version=2").fetchone():
        try:
            db.executescript("BEGIN IMMEDIATE;" + FTS + "COMMIT;")
        except sqlite3.OperationalError as exc:
            db.rollback()
            if "no such module: fts5" not in str(exc):
                raise
    return db
