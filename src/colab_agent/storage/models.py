from dataclasses import dataclass


@dataclass(frozen=True)
class SessionRecord:
    id: str
    title: str
    workspace_path: str
    profile: str
    model: str
    created_at: str
    updated_at: str
    metadata_json: str
    count: int = 0


@dataclass(frozen=True)
class MessageRecord:
    id: int
    session_id: str
    role: str
    content: str
    tool_calls_json: str
    tool_call_id: str | None
    tool_name: str | None
    token_estimate: int
    is_compacted_summary: int
    created_at: str


@dataclass(frozen=True)
class ToolLogRecord:
    id: int
    session_id: str
    message_id: int
    tool_name: str
    args_json: str
    result_excerpt: str
    approved_by: str
    duration_ms: int
    status: str
    created_at: str


@dataclass(frozen=True)
class RuntimeRecord:
    id: int
    adapter: str
    remote_id: str
    profile: str
    model: str
    gpu: str
    tunnel_url: str
    port: int
    status: str
    created_at: str
    last_seen_at: str
    signature: str
