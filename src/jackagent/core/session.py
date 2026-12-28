from __future__ import annotations

import contextlib
import json
import re
import secrets
import shutil
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from jackagent.core.events import utc_now_iso
from jackagent.core.observability import default_trace_dir, trace_file_path

SESSION_ID_PATTERN = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")

WorkspaceKey = tuple[str, frozenset[str]]
MEMORY_DELETE_RESULTS = frozenset(
    {
        "invalidated",
        "already_invalidated",
        "not_found",
        "not_curatable",
        "unsupported",
        "unavailable",
        "failed",
    }
)
MEMORY_PURGE_RESULTS = frozenset({"purged", "unsupported", "unavailable"})
MEMORY_RETAIN_OUTCOMES = frozenset({"accepted", "rejected", "unavailable"})


class SessionError(Exception):
    pass


def default_sessions_dir() -> Path:
    return Path.home() / ".jackagent" / "sessions"


def default_tmp_dir() -> Path:
    return Path.home() / ".jackagent" / "tmp"


def session_tmp_dir(session_id: str) -> Path:
    _validate_session_id(session_id)
    return default_tmp_dir() / session_id


_UNSAFE_CALL_ID = re.compile(r"[^A-Za-z0-9._-]")


def save_session_output(session_id: str, call_id: str, content: str) -> Path:
    outputs_dir = session_tmp_dir(session_id) / "outputs"
    outputs_dir.mkdir(parents=True, exist_ok=True)
    path = outputs_dir / f"{_safe_call_id(call_id)}.txt"
    path.write_text(content, encoding="utf-8")
    return path


def save_tool_result_archive(session_id: str, index: int, call_id: str, content: str) -> Path:
    archive_dir = session_tmp_dir(session_id) / "tool_results"
    archive_dir.mkdir(parents=True, exist_ok=True)
    path = archive_dir / f"{index:04d}-{_safe_call_id(call_id)}.txt"
    path.write_text(content, encoding="utf-8")
    return path


def _validate_session_id(session_id: str) -> None:
    if not SESSION_ID_PATTERN.match(session_id):
        raise SessionError(f"会话 ID 无效：{session_id}")


def _safe_call_id(call_id: str) -> str:
    cleaned = _UNSAFE_CALL_ID.sub("_", call_id).strip("._")
    return cleaned or "output"


def normalize_extra_dirs(cwd: Path, extra_dirs: Sequence[str | Path]) -> tuple[str, ...]:
    resolved: list[str] = []
    for raw in extra_dirs:
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = cwd / path
        resolved.append(str(path.resolve()))
    return tuple(resolved)


def workspace_key(cwd: Path | str, extra_dirs: Sequence[str | Path] = ()) -> WorkspaceKey:
    cwd_path = Path(cwd).resolve()
    return str(cwd_path), frozenset(normalize_extra_dirs(cwd_path, extra_dirs))


@dataclass(frozen=True)
class SessionMeta:
    id: str
    cwd: str
    workspace_extra_dirs: tuple[str, ...]
    model: str
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": "session_meta",
            "id": self.id,
            "cwd": self.cwd,
            "workspace_extra_dirs": list(self.workspace_extra_dirs),
            "model": self.model,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SessionMeta:
        session_id = _require_str(data, "id")
        if not SESSION_ID_PATTERN.match(session_id):
            raise SessionError(f"会话文件无效：会话 ID 格式错误 {session_id!r}")
        extra_raw = data.get("workspace_extra_dirs")
        if not isinstance(extra_raw, list) or not all(isinstance(item, str) for item in extra_raw):
            raise SessionError("会话文件无效：workspace_extra_dirs 字段缺失或类型错误。")
        return cls(
            id=session_id,
            cwd=_require_str(data, "cwd"),
            workspace_extra_dirs=tuple(extra_raw),
            model=_require_str(data, "model"),
            created_at=_require_str(data, "created_at"),
        )


@dataclass(frozen=True)
class UserMessageRecord:
    content: str
    ts: str


@dataclass(frozen=True)
class ToolCallRecord:
    call_id: str
    name: str
    args: dict[str, Any]
    risk: str
    ts: str


@dataclass(frozen=True)
class ToolResultRecord:
    call_id: str
    name: str
    ok: bool
    summary: str
    content: str
    ts: str


@dataclass(frozen=True)
class AssistantMessageRecord:
    content: str
    usage: dict[str, int] | None
    ts: str


@dataclass(frozen=True)
class MemoryRecallRecord:
    bank: str
    query: str
    hits: int
    injected_chars: int
    ts: str
    provenance_available: bool = True
    provenance_missing: int = 0


@dataclass(frozen=True)
class MemoryRetainRecord:
    bank: str
    chars: int
    operation_id: str | None
    ts: str
    candidate_count: int = 0
    retained_count: int = 0
    discarded_count: int = 0
    outcome: str = "accepted"
    reason: str | None = None


@dataclass(frozen=True)
class MemoryDeleteRecord:
    bank: str
    memory_id: str
    document_id: str | None
    result: str
    memory_units_deleted: int
    detail: str | None
    ts: str


@dataclass(frozen=True)
class MemoryPurgeRecord:
    bank: str
    result: str
    detail: str | None
    ts: str


@dataclass(frozen=True)
class ApprovalRecord:
    call_id: str
    decision: str
    ts: str


@dataclass(frozen=True)
class SummaryRecord:
    content: str
    replaced_until: str
    ts: str


SessionRecord = (
    UserMessageRecord
    | ToolCallRecord
    | ToolResultRecord
    | AssistantMessageRecord
    | MemoryRecallRecord
    | MemoryRetainRecord
    | MemoryDeleteRecord
    | MemoryPurgeRecord
    | ApprovalRecord
    | SummaryRecord
)


@dataclass
class Session:
    meta: SessionMeta
    path: Path
    _records: list[SessionRecord]

    @property
    def records(self) -> list[SessionRecord]:
        return list(self._records)

    @classmethod
    def create(
        cls,
        *,
        cwd: Path,
        workspace_extra_dirs: Sequence[str | Path],
        model: str,
        directory: Path,
    ) -> Session:
        resolved_cwd = cwd.resolve()
        meta = SessionMeta(
            id=_new_session_id(),
            cwd=str(resolved_cwd),
            workspace_extra_dirs=normalize_extra_dirs(resolved_cwd, workspace_extra_dirs),
            model=model,
            created_at=utc_now_iso(),
        )
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{meta.id}.jsonl"
        path.write_text(_dump_line(meta.to_dict()), encoding="utf-8")
        return cls(meta=meta, path=path, _records=[])

    @classmethod
    def load(cls, session_id: str, *, directory: Path) -> Session:
        _validate_session_id(session_id)
        path = directory / f"{session_id}.jsonl"
        if not path.is_file():
            raise SessionError(f"未找到会话：{session_id}")
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise SessionError(f"无法读取会话 {session_id}：{exc}") from exc
        lines = [line for line in text.splitlines() if line.strip()]
        if not lines:
            raise SessionError(f"会话文件损坏：{session_id}")
        meta = _parse_meta_line(lines[0], session_id)
        if meta.id != session_id:
            raise SessionError(f"会话文件无效：文件内 ID {meta.id} 与请求的 {session_id} 不一致。")
        records = [
            _parse_record_line(line, session_id, index)
            for index, line in enumerate(lines[1:], start=2)
        ]
        return cls(meta=meta, path=path, _records=records)

    def append_user_message(self, content: str) -> UserMessageRecord:
        record = UserMessageRecord(content=content, ts=utc_now_iso())
        self._append(record)
        return record

    def append_tool_call(
        self,
        *,
        call_id: str,
        name: str,
        args: dict[str, Any],
        risk: str,
    ) -> ToolCallRecord:
        record = ToolCallRecord(call_id=call_id, name=name, args=args, risk=risk, ts=utc_now_iso())
        self._append(record)
        return record

    def append_tool_result(
        self,
        *,
        call_id: str,
        name: str,
        ok: bool,
        content: str,
    ) -> ToolResultRecord:
        record = ToolResultRecord(
            call_id=call_id,
            name=name,
            ok=ok,
            summary=_summarize(content),
            content=content,
            ts=utc_now_iso(),
        )
        self._append(record)
        return record

    def append_assistant_message(
        self,
        content: str,
        usage: dict[str, int] | None = None,
    ) -> AssistantMessageRecord:
        record = AssistantMessageRecord(content=content, usage=usage, ts=utc_now_iso())
        self._append(record)
        return record

    def append_memory_recall(
        self,
        *,
        bank: str,
        query: str,
        hits: int,
        injected_chars: int,
        provenance_available: bool = True,
        provenance_missing: int = 0,
    ) -> MemoryRecallRecord:
        if (
            isinstance(provenance_missing, bool)
            or not isinstance(provenance_missing, int)
            or provenance_missing < 0
        ):
            raise ValueError("provenance_missing must be a non-negative integer")
        record = MemoryRecallRecord(
            bank=bank,
            query=query,
            hits=hits,
            injected_chars=injected_chars,
            ts=utc_now_iso(),
            provenance_available=provenance_available,
            provenance_missing=provenance_missing,
        )
        self._append(record)
        return record

    def append_memory_retain(
        self,
        *,
        bank: str,
        chars: int,
        operation_id: str | None,
        candidate_count: int = 0,
        retained_count: int = 0,
        discarded_count: int = 0,
        outcome: str = "accepted",
        reason: str | None = None,
    ) -> MemoryRetainRecord:
        if outcome not in MEMORY_RETAIN_OUTCOMES:
            raise ValueError("memory_retain outcome is not a logical outcome")
        counts = (candidate_count, retained_count, discarded_count)
        if any(
            isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in counts
        ):
            raise ValueError("memory_retain counts must be non-negative integers")
        if retained_count > candidate_count:
            raise ValueError("retained_count must not exceed candidate_count")
        if discarded_count != candidate_count - retained_count:
            raise ValueError("discarded_count must equal candidate_count - retained_count")
        record = MemoryRetainRecord(
            bank=bank,
            chars=chars,
            operation_id=operation_id,
            ts=utc_now_iso(),
            candidate_count=candidate_count,
            retained_count=retained_count,
            discarded_count=discarded_count,
            outcome=outcome,
            reason=reason,
        )
        self._append(record)
        return record

    def append_memory_delete(
        self,
        *,
        bank: str,
        memory_id: str,
        document_id: str | None,
        result: str,
        memory_units_deleted: int,
        detail: str | None,
    ) -> MemoryDeleteRecord:
        if result not in MEMORY_DELETE_RESULTS:
            raise ValueError("memory_delete result is not a logical outcome")
        if (
            isinstance(memory_units_deleted, bool)
            or not isinstance(memory_units_deleted, int)
            or memory_units_deleted != 0
        ):
            raise ValueError("memory_units_deleted must be zero for logical deletion")
        record = MemoryDeleteRecord(
            bank=bank,
            memory_id=memory_id,
            document_id=document_id,
            result=result,
            memory_units_deleted=memory_units_deleted,
            detail=detail,
            ts=utc_now_iso(),
        )
        self._append(record)
        return record

    def append_memory_purge(
        self,
        *,
        bank: str,
        result: str,
        detail: str | None,
    ) -> MemoryPurgeRecord:
        record = MemoryPurgeRecord(
            bank=bank,
            result=result,
            detail=detail,
            ts=utc_now_iso(),
        )
        self._append(record)
        return record

    def append_approval(self, *, call_id: str, decision: str) -> ApprovalRecord:
        record = ApprovalRecord(call_id=call_id, decision=decision, ts=utc_now_iso())
        self._append(record)
        return record

    def append_summary(self, *, content: str, replaced_until: str) -> SummaryRecord:
        record = SummaryRecord(content=content, replaced_until=replaced_until, ts=utc_now_iso())
        self._append(record)
        return record

    def _append(self, record: SessionRecord) -> None:
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(_dump_line(_record_to_dict(record)))
        self._records.append(record)


class SessionStore:
    def __init__(self, directory: Path | None = None, trace_dir: Path | None = None) -> None:
        self._directory = default_sessions_dir() if directory is None else directory
        self._trace_dir = trace_dir

    @property
    def directory(self) -> Path:
        return self._directory

    def create(
        self,
        *,
        cwd: Path,
        workspace_extra_dirs: Sequence[str | Path],
        model: str,
    ) -> Session:
        return Session.create(
            cwd=cwd,
            workspace_extra_dirs=workspace_extra_dirs,
            model=model,
            directory=self._directory,
        )

    def load(self, session_id: str) -> Session:
        return Session.load(session_id, directory=self._directory)

    def delete(self, session_id: str) -> None:
        _validate_session_id(session_id)
        path = self._directory / f"{session_id}.jsonl"
        if not path.is_file():
            raise SessionError(f"未找到会话：{session_id}")
        path.unlink()
        shutil.rmtree(session_tmp_dir(session_id), ignore_errors=True)
        trace_dir = default_trace_dir() if self._trace_dir is None else self._trace_dir
        with contextlib.suppress(OSError):
            trace_file_path(trace_dir, session_id).unlink()

    def list_sessions(self, *, workspace: WorkspaceKey | None = None) -> list[SessionMeta]:
        if not self._directory.is_dir():
            return []
        metas: list[SessionMeta] = []
        for path in self._directory.glob("*.jsonl"):
            try:
                meta = _read_meta(path)
            except SessionError:
                continue
            meta_key = workspace_key(meta.cwd, meta.workspace_extra_dirs)
            if workspace is not None and meta_key != workspace:
                continue
            metas.append(meta)
        metas.sort(key=lambda meta: (meta.created_at, meta.id), reverse=True)
        return metas

    def find_latest(
        self,
        *,
        cwd: Path,
        workspace_extra_dirs: Sequence[str | Path] = (),
    ) -> SessionMeta | None:
        sessions = self.list_sessions(workspace=workspace_key(cwd, workspace_extra_dirs))
        return sessions[0] if sessions else None


def _new_session_id() -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"{stamp}-{secrets.token_hex(3)}"


def _summarize(content: str, limit: int = 120) -> str:
    return " ".join(content.split())[:limit]


def _dump_line(data: Mapping[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False) + "\n"


def _require_str(data: Mapping[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str):
        raise SessionError(f"会话文件无效：字段 {key} 缺失或类型错误。")
    return value


def _require_int(data: Mapping[str, Any], key: str, session_id: str, line_number: int) -> int:
    value = data.get(key)
    if not isinstance(value, int) or isinstance(value, bool):
        raise SessionError(f"会话 {session_id} 第 {line_number} 行 {key} 字段类型错误。")
    return value


def _optional_str(value: Any, key: str, session_id: str, line_number: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise SessionError(f"会话 {session_id} 第 {line_number} 行 {key} 字段类型错误。")
    return value


def _optional_int(
    value: Any,
    key: str,
    session_id: str,
    line_number: int,
    *,
    default: int,
) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise SessionError(f"会话 {session_id} 第 {line_number} 行 {key} 字段类型错误。")
    return value


def _optional_bool(
    value: Any,
    key: str,
    session_id: str,
    line_number: int,
    *,
    default: bool,
) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        raise SessionError(f"会话 {session_id} 第 {line_number} 行 {key} 字段类型错误。")
    return value


def _optional_retain_outcome(value: Any, session_id: str, line_number: int) -> str:
    if value is None:
        return "accepted"
    if not isinstance(value, str) or value not in MEMORY_RETAIN_OUTCOMES:
        raise SessionError(f"会话 {session_id} 第 {line_number} 行 outcome 字段无效。")
    return value


def _require_result(
    data: Mapping[str, Any],
    key: str,
    allowed: frozenset[str],
    session_id: str,
    line_number: int,
) -> str:
    value = data.get(key)
    if not isinstance(value, str) or value not in allowed:
        raise SessionError(f"会话 {session_id} 第 {line_number} 行 {key} 字段无效。")
    return value


def _load_json_line(line: str, session_id: str, line_number: int) -> dict[str, Any]:
    try:
        data = json.loads(line)
    except json.JSONDecodeError as exc:
        raise SessionError(f"会话 {session_id} 第 {line_number} 行不是合法 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise SessionError(f"会话 {session_id} 第 {line_number} 行不是 JSON 对象。")
    return data


def _parse_meta_line(line: str, session_id: str) -> SessionMeta:
    data = _load_json_line(line, session_id, 1)
    if data.get("type") != "session_meta":
        raise SessionError(f"会话文件无效：{session_id} 首行不是 session_meta。")
    return SessionMeta.from_dict(data)


def _parse_record_line(line: str, session_id: str, line_number: int) -> SessionRecord:
    data = _load_json_line(line, session_id, line_number)
    record_type = data.get("type")
    ts = _require_str(data, "ts")
    if record_type == "user_message":
        return UserMessageRecord(content=_require_str(data, "content"), ts=ts)
    if record_type == "tool_call":
        args = data.get("args")
        if not isinstance(args, dict):
            raise SessionError(f"会话 {session_id} 第 {line_number} 行 args 字段类型错误。")
        return ToolCallRecord(
            call_id=_require_str(data, "call_id"),
            name=_require_str(data, "name"),
            args=args,
            risk=_require_str(data, "risk"),
            ts=ts,
        )
    if record_type == "tool_result":
        ok = data.get("ok")
        if not isinstance(ok, bool):
            raise SessionError(f"会话 {session_id} 第 {line_number} 行 ok 字段类型错误。")
        return ToolResultRecord(
            call_id=_require_str(data, "call_id"),
            name=_require_str(data, "name"),
            ok=ok,
            summary=_require_str(data, "summary"),
            content=_require_str(data, "content"),
            ts=ts,
        )
    if record_type == "assistant_message":
        return AssistantMessageRecord(
            content=_require_str(data, "content"),
            usage=_parse_usage(data.get("usage"), session_id, line_number),
            ts=ts,
        )
    if record_type == "memory_recall":
        return MemoryRecallRecord(
            bank=_require_str(data, "bank"),
            query=_require_str(data, "query"),
            hits=_require_int(data, "hits", session_id, line_number),
            injected_chars=_require_int(data, "injected_chars", session_id, line_number),
            ts=ts,
            provenance_available=_optional_bool(
                data.get("provenance_available"),
                "provenance_available",
                session_id,
                line_number,
                default=True,
            ),
            provenance_missing=_optional_int(
                data.get("provenance_missing"),
                "provenance_missing",
                session_id,
                line_number,
                default=0,
            ),
        )
    if record_type == "memory_retain":
        return MemoryRetainRecord(
            bank=_require_str(data, "bank"),
            chars=_require_int(data, "chars", session_id, line_number),
            operation_id=_optional_str(
                data.get("operation_id"),
                "operation_id",
                session_id,
                line_number,
            ),
            ts=ts,
            candidate_count=_optional_int(
                data.get("candidate_count"),
                "candidate_count",
                session_id,
                line_number,
                default=0,
            ),
            retained_count=_optional_int(
                data.get("retained_count"),
                "retained_count",
                session_id,
                line_number,
                default=0,
            ),
            discarded_count=_optional_int(
                data.get("discarded_count"),
                "discarded_count",
                session_id,
                line_number,
                default=0,
            ),
            outcome=_optional_retain_outcome(data.get("outcome"), session_id, line_number),
            reason=_optional_str(data.get("reason"), "reason", session_id, line_number),
        )
    if record_type == "memory_delete":
        result = _require_result(
            data,
            "result",
            MEMORY_DELETE_RESULTS,
            session_id,
            line_number,
        )
        memory_units_deleted = _require_int(
            data,
            "memory_units_deleted",
            session_id,
            line_number,
        )
        if memory_units_deleted != 0:
            raise SessionError(f"会话 {session_id} 第 {line_number} 行 memory_delete 状态不一致。")
        return MemoryDeleteRecord(
            bank=_require_str(data, "bank"),
            memory_id=_require_str(data, "memory_id"),
            document_id=_optional_str(
                data.get("document_id"),
                "document_id",
                session_id,
                line_number,
            ),
            result=result,
            memory_units_deleted=memory_units_deleted,
            detail=_optional_str(data.get("detail"), "detail", session_id, line_number),
            ts=ts,
        )
    if record_type == "memory_purge":
        result = _require_result(
            data,
            "result",
            MEMORY_PURGE_RESULTS,
            session_id,
            line_number,
        )
        if "memory_units_deleted" in data or "deleted_units" in data:
            raise SessionError(f"会话 {session_id} 第 {line_number} 行 memory_purge 状态不一致。")
        return MemoryPurgeRecord(
            bank=_require_str(data, "bank"),
            result=result,
            detail=_optional_str(data.get("detail"), "detail", session_id, line_number),
            ts=ts,
        )
    if record_type == "approval":
        return ApprovalRecord(
            call_id=_require_str(data, "call_id"),
            decision=_require_str(data, "decision"),
            ts=ts,
        )
    if record_type == "summary":
        return SummaryRecord(
            content=_require_str(data, "content"),
            replaced_until=_require_str(data, "replaced_until"),
            ts=ts,
        )
    raise SessionError(f"会话 {session_id} 第 {line_number} 行类型未知：{record_type!r}")


def _parse_usage(value: Any, session_id: str, line_number: int) -> dict[str, int] | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise SessionError(f"会话 {session_id} 第 {line_number} 行 usage 字段类型错误。")
    usage: dict[str, int] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not isinstance(item, int) or isinstance(item, bool):
            raise SessionError(f"会话 {session_id} 第 {line_number} 行 usage 字段类型错误。")
        usage[key] = item
    return usage


def _record_to_dict(record: SessionRecord) -> dict[str, Any]:
    if isinstance(record, UserMessageRecord):
        return {"type": "user_message", "content": record.content, "ts": record.ts}
    if isinstance(record, ToolCallRecord):
        return {
            "type": "tool_call",
            "call_id": record.call_id,
            "name": record.name,
            "args": record.args,
            "risk": record.risk,
            "ts": record.ts,
        }
    if isinstance(record, ToolResultRecord):
        return {
            "type": "tool_result",
            "call_id": record.call_id,
            "name": record.name,
            "ok": record.ok,
            "summary": record.summary,
            "content": record.content,
            "ts": record.ts,
        }
    if isinstance(record, MemoryRecallRecord):
        return {
            "type": "memory_recall",
            "bank": record.bank,
            "query": record.query,
            "hits": record.hits,
            "injected_chars": record.injected_chars,
            "ts": record.ts,
            "provenance_available": record.provenance_available,
            "provenance_missing": record.provenance_missing,
        }
    if isinstance(record, MemoryRetainRecord):
        data: dict[str, Any] = {
            "type": "memory_retain",
            "bank": record.bank,
            "chars": record.chars,
            "ts": record.ts,
            "candidate_count": record.candidate_count,
            "retained_count": record.retained_count,
            "discarded_count": record.discarded_count,
            "outcome": record.outcome,
        }
        if record.operation_id is not None:
            data["operation_id"] = record.operation_id
        if record.reason is not None:
            data["reason"] = record.reason
        return data
    if isinstance(record, MemoryDeleteRecord):
        delete_data: dict[str, Any] = {
            "type": "memory_delete",
            "bank": record.bank,
            "memory_id": record.memory_id,
            "result": record.result,
            "memory_units_deleted": record.memory_units_deleted,
            "ts": record.ts,
        }
        if record.document_id is not None:
            delete_data["document_id"] = record.document_id
        if record.detail is not None:
            delete_data["detail"] = record.detail
        return delete_data
    if isinstance(record, MemoryPurgeRecord):
        purge_data: dict[str, Any] = {
            "type": "memory_purge",
            "bank": record.bank,
            "result": record.result,
            "ts": record.ts,
        }
        if record.detail is not None:
            purge_data["detail"] = record.detail
        return purge_data
    if isinstance(record, ApprovalRecord):
        return {
            "type": "approval",
            "call_id": record.call_id,
            "decision": record.decision,
            "ts": record.ts,
        }
    if isinstance(record, SummaryRecord):
        return {
            "type": "summary",
            "content": record.content,
            "replaced_until": record.replaced_until,
            "ts": record.ts,
        }
    data = {
        "type": "assistant_message",
        "content": record.content,
        "ts": record.ts,
    }
    if record.usage is not None:
        data["usage"] = record.usage
    return data


def _read_meta(path: Path) -> SessionMeta:
    try:
        with path.open(encoding="utf-8") as handle:
            first_line = handle.readline()
    except (OSError, UnicodeDecodeError) as exc:
        raise SessionError(f"无法读取会话文件 {path}：{exc}") from exc
    if not first_line.strip():
        raise SessionError(f"会话文件损坏：{path}")
    return _parse_meta_line(first_line, path.stem)
