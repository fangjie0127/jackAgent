from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from jackagent.core.session import (
    SESSION_ID_PATTERN,
    AssistantMessageRecord,
    MemoryDeleteRecord,
    MemoryPurgeRecord,
    MemoryRecallRecord,
    MemoryRetainRecord,
    Session,
    SessionError,
    SessionStore,
    SummaryRecord,
    ToolCallRecord,
    ToolResultRecord,
    UserMessageRecord,
    save_session_output,
    session_tmp_dir,
    workspace_key,
)


def test_session_create_writes_meta_first_line(home_dir: Path, workdir: Path) -> None:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="deepseek-chat")
    assert SESSION_ID_PATTERN.match(session.meta.id)
    assert session.path == home_dir / ".jackagent" / "sessions" / f"{session.meta.id}.jsonl"
    lines = session.path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    meta = json.loads(lines[0])
    assert meta["type"] == "session_meta"
    assert meta["id"] == session.meta.id
    assert meta["cwd"] == str(workdir.resolve())
    assert meta["workspace_extra_dirs"] == []
    assert meta["model"] == "deepseek-chat"
    assert datetime.fromisoformat(meta["created_at"]).tzinfo is not None
    assert session.records == []


def test_session_create_and_load_with_explicit_directory(tmp_path: Path) -> None:
    directory = tmp_path / "sessions"
    session = Session.create(
        cwd=tmp_path,
        workspace_extra_dirs=["sub"],
        model="custom",
        directory=directory,
    )
    assert session.meta.workspace_extra_dirs == (str((tmp_path / "sub").resolve()),)
    loaded = Session.load(session.meta.id, directory=directory)
    assert loaded.meta == session.meta
    assert loaded.path == session.path


def test_session_append_and_load_roundtrip(home_dir: Path, workdir: Path) -> None:
    store = SessionStore()
    session = store.create(cwd=workdir, workspace_extra_dirs=[], model="deepseek-chat")
    session.append_user_message("读 README")
    session.append_tool_call(
        call_id="c1",
        name="read_file",
        args={"file_path": "README.md"},
        risk="readonly",
    )
    session.append_tool_result(
        call_id="c1",
        name="read_file",
        ok=True,
        content="hello world\n",
    )
    session.append_assistant_message("总结：hello", {"input": 10, "output": 4})

    lines = session.path.read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    assert [record["type"] for record in records] == [
        "session_meta",
        "user_message",
        "tool_call",
        "tool_result",
        "assistant_message",
    ]
    assert all("ts" in record for record in records[1:])
    assert records[2]["args"] == {"file_path": "README.md"}
    assert records[3]["summary"] == "hello world"
    assert records[3]["content"] == "hello world\n"
    assert records[4]["usage"] == {"input": 10, "output": 4}

    loaded = store.load(session.meta.id)
    assert loaded.meta == session.meta
    assert loaded.records == session.records
    user_record, call_record, result_record, assistant_record = loaded.records
    assert isinstance(user_record, UserMessageRecord)
    assert user_record.content == "读 README"
    assert isinstance(call_record, ToolCallRecord)
    assert call_record.call_id == "c1"
    assert call_record.name == "read_file"
    assert call_record.args == {"file_path": "README.md"}
    assert call_record.risk == "readonly"
    assert isinstance(result_record, ToolResultRecord)
    assert result_record.ok is True
    assert result_record.summary == "hello world"
    assert result_record.content == "hello world\n"
    assert isinstance(assistant_record, AssistantMessageRecord)
    assert assistant_record.content == "总结：hello"
    assert assistant_record.usage == {"input": 10, "output": 4}


def test_session_load_then_append_writes_same_file(home_dir: Path, workdir: Path) -> None:
    store = SessionStore()
    session = store.create(cwd=workdir, workspace_extra_dirs=[], model="deepseek-chat")
    session.append_user_message("first")

    resumed = store.load(session.meta.id)
    resumed.append_assistant_message("first answer")
    resumed.append_user_message("second")
    resumed.append_assistant_message("second answer")

    again = store.load(session.meta.id)
    assert again.path == session.path
    assert len(session.path.read_text(encoding="utf-8").splitlines()) == 5
    assert [type(record).__name__ for record in again.records] == [
        "UserMessageRecord",
        "AssistantMessageRecord",
        "UserMessageRecord",
        "AssistantMessageRecord",
    ]


def test_session_records_property_returns_copy(home_dir: Path, workdir: Path) -> None:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    session.append_user_message("hi")
    records = session.records
    records.clear()
    assert len(session.records) == 1


def test_find_latest_matches_workspace_exactly(
    home_dir: Path, tmp_path: Path, workdir: Path
) -> None:
    store = SessionStore()
    other = tmp_path / "other"
    other.mkdir()
    extra = tmp_path / "extra"
    extra.mkdir()

    first = store.create(cwd=workdir, workspace_extra_dirs=[], model="m1")
    time.sleep(0.002)
    second = store.create(cwd=workdir, workspace_extra_dirs=[str(extra)], model="m2")
    time.sleep(0.002)
    third = store.create(cwd=other, workspace_extra_dirs=[], model="m3")

    latest_workdir = store.find_latest(cwd=workdir, workspace_extra_dirs=[])
    latest_extra = store.find_latest(cwd=workdir, workspace_extra_dirs=[str(extra)])
    latest_other = store.find_latest(cwd=other, workspace_extra_dirs=[])
    assert latest_workdir is not None
    assert latest_extra is not None
    assert latest_other is not None
    assert latest_workdir.id == first.meta.id
    assert latest_extra.id == second.meta.id
    assert latest_other.id == third.meta.id
    assert store.find_latest(cwd=other, workspace_extra_dirs=[str(extra)]) is None


def test_find_latest_normalizes_relative_extra_dirs(home_dir: Path, workdir: Path) -> None:
    store = SessionStore()
    inside = workdir / "inside"
    inside.mkdir()
    session = store.create(cwd=workdir, workspace_extra_dirs=["inside"], model="m")
    assert session.meta.workspace_extra_dirs == (str(inside.resolve()),)

    latest = store.find_latest(cwd=workdir, workspace_extra_dirs=["inside"])
    assert latest is not None
    assert latest.id == session.meta.id
    latest_abs = store.find_latest(cwd=workdir, workspace_extra_dirs=[str(inside)])
    assert latest_abs is not None
    assert latest_abs.id == session.meta.id
    assert store.find_latest(cwd=workdir, workspace_extra_dirs=[]) is None


def test_list_sessions_newest_first_and_filters_workspace(
    home_dir: Path, tmp_path: Path, workdir: Path
) -> None:
    store = SessionStore()
    other = tmp_path / "other"
    other.mkdir()

    first = store.create(cwd=workdir, workspace_extra_dirs=[], model="m1")
    time.sleep(0.002)
    second = store.create(cwd=other, workspace_extra_dirs=[], model="m2")
    time.sleep(0.002)
    third = store.create(cwd=workdir, workspace_extra_dirs=[], model="m3")

    assert [meta.id for meta in store.list_sessions()] == [
        third.meta.id,
        second.meta.id,
        first.meta.id,
    ]
    filtered = store.list_sessions(workspace=workspace_key(workdir, []))
    assert [meta.id for meta in filtered] == [third.meta.id, first.meta.id]


def test_list_sessions_returns_empty_without_directory(tmp_path: Path) -> None:
    store = SessionStore(directory=tmp_path / "missing")
    assert store.list_sessions() == []
    assert store.find_latest(cwd=tmp_path) is None


def test_list_sessions_skips_corrupt_files(home_dir: Path, workdir: Path) -> None:
    store = SessionStore()
    session = store.create(cwd=workdir, workspace_extra_dirs=[], model="m")
    corrupt = store.directory / "20200101-000000-000000.jsonl"
    corrupt.write_text("garbage\n", encoding="utf-8")
    assert [meta.id for meta in store.list_sessions()] == [session.meta.id]


def test_load_missing_or_invalid_session_raises_session_error(
    home_dir: Path, workdir: Path
) -> None:
    store = SessionStore()
    with pytest.raises(SessionError, match="未找到会话"):
        store.load("20260101-000000-abcdef")
    with pytest.raises(SessionError, match="会话 ID 无效"):
        store.load("../../etc/passwd")


def test_load_corrupt_session_raises_session_error(home_dir: Path, workdir: Path) -> None:
    store = SessionStore()
    store.directory.mkdir(parents=True, exist_ok=True)
    path = store.directory / "20260101-000000-abcdef.jsonl"

    path.write_text("not json\n", encoding="utf-8")
    with pytest.raises(SessionError):
        store.load("20260101-000000-abcdef")

    path.write_text('{"type":"session_meta","id":"20260101-000000-abcdef"}\n', encoding="utf-8")
    with pytest.raises(SessionError):
        store.load("20260101-000000-abcdef")

    path.write_text(
        '{"type":"session_meta","id":"20260101-000000-abcdef","cwd":"/x",'
        '"workspace_extra_dirs":[],"model":"m","created_at":"t"}\n'
        '{"type":"bogus","ts":"t"}\n',
        encoding="utf-8",
    )
    with pytest.raises(SessionError, match="类型未知"):
        store.load("20260101-000000-abcdef")

    path.write_text('{"type":"user_message","content":"x","ts":"t"}\n', encoding="utf-8")
    with pytest.raises(SessionError, match="首行"):
        store.load("20260101-000000-abcdef")


def test_session_memory_audit_records_roundtrip(home_dir: Path, workdir: Path) -> None:
    store = SessionStore()
    session = store.create(cwd=workdir, workspace_extra_dirs=[], model="m")
    session.append_user_message("问题")
    session.append_memory_recall(
        bank="jackagent-abc",
        query="问题",
        hits=2,
        injected_chars=64,
    )
    session.append_assistant_message("回答")
    session.append_memory_retain(bank="jackagent-abc", chars=12, operation_id="op-1")
    session.append_memory_retain(bank="jackagent-abc", chars=8, operation_id=None)

    lines = session.path.read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    assert [record["type"] for record in records] == [
        "session_meta",
        "user_message",
        "memory_recall",
        "assistant_message",
        "memory_retain",
        "memory_retain",
    ]
    assert records[2]["bank"] == "jackagent-abc"
    assert records[2]["query"] == "问题"
    assert records[2]["hits"] == 2
    assert records[2]["injected_chars"] == 64
    assert "ts" in records[2]
    assert records[4]["bank"] == "jackagent-abc"
    assert records[4]["chars"] == 12
    assert records[4]["operation_id"] == "op-1"
    assert "operation_id" not in records[5]

    loaded = store.load(session.meta.id)
    assert loaded.records == session.records
    recall_record = loaded.records[1]
    assert isinstance(recall_record, MemoryRecallRecord)
    assert recall_record.hits == 2
    assert recall_record.injected_chars == 64
    retain_records = [record for record in loaded.records if isinstance(record, MemoryRetainRecord)]
    assert retain_records[0].operation_id == "op-1"
    assert retain_records[1].operation_id is None


def test_session_memory_record_invalid_fields_raise_session_error(
    home_dir: Path, workdir: Path
) -> None:
    store = SessionStore()
    store.directory.mkdir(parents=True, exist_ok=True)
    path = store.directory / "20260101-000000-abcdef.jsonl"
    meta_line = (
        '{"type":"session_meta","id":"20260101-000000-abcdef","cwd":"/x",'
        '"workspace_extra_dirs":[],"model":"m","created_at":"t"}'
    )
    recall_base = {
        "type": "memory_recall",
        "bank": "b",
        "query": "q",
        "hits": 1,
        "injected_chars": 2,
        "ts": "t",
    }
    invalid_recalls = [
        {**recall_base, "hits": "1"},
        {**recall_base, "hits": True},
        {**recall_base, "injected_chars": 1.5},
        {**recall_base, "bank": 3},
        {key: value for key, value in recall_base.items() if key != "query"},
    ]
    for record in invalid_recalls:
        path.write_text(f"{meta_line}\n{json.dumps(record)}\n", encoding="utf-8")
        with pytest.raises(SessionError):
            store.load("20260101-000000-abcdef")


def test_memory_delete_and_purge_records_round_trip(home_dir: Path, workdir: Path) -> None:
    store = SessionStore()
    session = store.create(cwd=workdir, workspace_extra_dirs=[], model="memory-governance")
    delete_record = session.append_memory_delete(
        bank="jackagent-abc",
        memory_id="memory-1",
        document_id="document-1",
        result="invalidated",
        memory_units_deleted=0,
        detail=None,
    )
    purge_record = session.append_memory_purge(
        bank="jackagent-abc",
        result="purged",
        detail="delete_bank accepted",
    )

    lines = session.path.read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    assert [record["type"] for record in records] == [
        "session_meta",
        "memory_delete",
        "memory_purge",
    ]
    assert records[1] == {
        "type": "memory_delete",
        "bank": "jackagent-abc",
        "memory_id": "memory-1",
        "document_id": "document-1",
        "result": "invalidated",
        "memory_units_deleted": 0,
        "ts": delete_record.ts,
    }
    assert records[2] == {
        "type": "memory_purge",
        "bank": "jackagent-abc",
        "result": "purged",
        "detail": "delete_bank accepted",
        "ts": purge_record.ts,
    }

    loaded = store.load(session.meta.id)
    assert loaded.records == session.records
    assert isinstance(loaded.records[0], MemoryDeleteRecord)
    assert isinstance(loaded.records[1], MemoryPurgeRecord)

    invalid_deletes: list[tuple[str, Any]] = [
        ("deleted", 0),
        ("invalidated", 1),
        ("physically-removed", 0),
        ("invalidated", False),
        ("invalidated", 0.0),
    ]
    for result, memory_units_deleted in invalid_deletes:
        with pytest.raises(ValueError, match=r"memory_delete|memory_units_deleted"):
            session.append_memory_delete(
                bank="jackagent-abc",
                memory_id="memory-1",
                document_id=None,
                result=result,
                memory_units_deleted=memory_units_deleted,
                detail=None,
            )


def test_memory_governance_records_reject_invalid_fields(home_dir: Path, workdir: Path) -> None:
    store = SessionStore()
    store.directory.mkdir(parents=True, exist_ok=True)
    path = store.directory / "20260101-000000-abcdef.jsonl"
    meta_line = (
        '{"type":"session_meta","id":"20260101-000000-abcdef","cwd":"/x",'
        '"workspace_extra_dirs":[],"model":"memory-governance","created_at":"t"}'
    )
    delete_base: dict[str, Any] = {
        "type": "memory_delete",
        "bank": "b",
        "memory_id": "m",
        "result": "invalidated",
        "memory_units_deleted": 0,
        "ts": "t",
    }
    invalid_deletes = [
        {**delete_base, "bank": 4},
        {**delete_base, "memory_id": None},
        {**delete_base, "document_id": 5},
        {**delete_base, "result": "deleted"},
        {**delete_base, "result": "ok"},
        {**delete_base, "result": 7},
        {**delete_base, "memory_units_deleted": True},
        {**delete_base, "memory_units_deleted": "1"},
        {**delete_base, "memory_units_deleted": 1},
        {**delete_base, "memory_units_deleted": 2},
        {**delete_base, "memory_units_deleted": -1},
        {**delete_base, "result": "already_invalidated", "memory_units_deleted": 1},
        {**delete_base, "result": "not_found", "memory_units_deleted": 1},
        {**delete_base, "result": "not_curatable", "memory_units_deleted": 1},
        {**delete_base, "result": "unsupported", "memory_units_deleted": 1},
        {**delete_base, "result": "unavailable", "memory_units_deleted": 1},
        {**delete_base, "result": "failed", "memory_units_deleted": 1},
        {**delete_base, "detail": 8},
        {key: value for key, value in delete_base.items() if key != "memory_id"},
    ]
    record: dict[str, Any]
    for record in invalid_deletes:
        path.write_text(f"{meta_line}\n{json.dumps(record)}\n", encoding="utf-8")
        with pytest.raises(SessionError):
            store.load("20260101-000000-abcdef")

    purge_base: dict[str, Any] = {
        "type": "memory_purge",
        "bank": "b",
        "result": "purged",
        "ts": "t",
    }
    invalid_purges = [
        {**purge_base, "bank": 4},
        {**purge_base, "result": "ok"},
        {**purge_base, "result": 7},
        {**purge_base, "detail": 8},
        {**purge_base, "memory_units_deleted": 1},
        {**purge_base, "deleted_units": True},
        {key: value for key, value in purge_base.items() if key != "result"},
    ]
    for record in invalid_purges:
        path.write_text(f"{meta_line}\n{json.dumps(record)}\n", encoding="utf-8")
        with pytest.raises(SessionError):
            store.load("20260101-000000-abcdef")

    retain_base = {
        "type": "memory_retain",
        "bank": "b",
        "chars": 4,
        "ts": "t",
    }
    invalid_retains = [
        {**retain_base, "chars": "4"},
        {**retain_base, "chars": False},
        {**retain_base, "operation_id": 7},
        {key: value for key, value in retain_base.items() if key != "bank"},
    ]
    for record in invalid_retains:
        path.write_text(f"{meta_line}\n{json.dumps(record)}\n", encoding="utf-8")
        with pytest.raises(SessionError):
            store.load("20260101-000000-abcdef")


def test_save_session_output_writes_under_session_tmp_dir(home_dir: Path, workdir: Path) -> None:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    path = save_session_output(session.meta.id, "call_1", "完整输出\n")

    assert path == home_dir / ".jackagent" / "tmp" / session.meta.id / "outputs" / "call_1.txt"
    assert path.read_text(encoding="utf-8") == "完整输出\n"
    assert session_tmp_dir(session.meta.id) == home_dir / ".jackagent" / "tmp" / session.meta.id


def test_save_session_output_sanitizes_call_id_and_rejects_invalid_session(
    home_dir: Path, workdir: Path
) -> None:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    outputs = home_dir / ".jackagent" / "tmp" / session.meta.id / "outputs"

    for call_id in ("../../evil", "..", "...", "a/b c", "call_1"):
        path = save_session_output(session.meta.id, call_id, "x")
        assert path.parent == outputs

    assert save_session_output(session.meta.id, "../../evil", "x") == outputs / "evil.txt"
    assert save_session_output(session.meta.id, "..", "x") == outputs / "output.txt"
    assert save_session_output(session.meta.id, "a/b c", "x") == outputs / "a_b_c.txt"
    with pytest.raises(SessionError, match="会话 ID 无效"):
        save_session_output("../escape", "c1", "x")


def test_store_delete_removes_session_file_and_tmp_dir(home_dir: Path, workdir: Path) -> None:
    store = SessionStore()
    session = store.create(cwd=workdir, workspace_extra_dirs=[], model="m")
    output = save_session_output(session.meta.id, "c1", "out")
    assert output.is_file()

    store.delete(session.meta.id)

    assert not session.path.exists()
    assert not session_tmp_dir(session.meta.id).exists()
    assert store.list_sessions() == []


def test_store_delete_removes_trace_file_with_configured_trace_dir(tmp_path: Path) -> None:
    store = SessionStore(directory=tmp_path / "sessions", trace_dir=tmp_path / "traces")
    session = store.create(cwd=tmp_path, workspace_extra_dirs=[], model="m")
    trace = tmp_path / "traces" / f"{session.meta.id}.jsonl"
    trace.parent.mkdir(parents=True)
    trace.write_text('{"span":"turn"}\n', encoding="utf-8")

    store.delete(session.meta.id)

    assert not trace.exists()
    assert not session.path.exists()


def test_store_delete_removes_default_trace_file(home_dir: Path, workdir: Path) -> None:
    store = SessionStore()
    session = store.create(cwd=workdir, workspace_extra_dirs=[], model="m")
    trace = home_dir / ".jackagent" / "traces" / f"{session.meta.id}.jsonl"
    trace.parent.mkdir(parents=True)
    trace.write_text('{"span":"turn"}\n', encoding="utf-8")

    store.delete(session.meta.id)

    assert not trace.exists()


def test_store_delete_ignores_missing_trace_file(tmp_path: Path) -> None:
    store = SessionStore(directory=tmp_path / "sessions", trace_dir=tmp_path / "traces")
    session = store.create(cwd=tmp_path, workspace_extra_dirs=[], model="m")

    store.delete(session.meta.id)

    assert not session.path.exists()


def test_store_delete_missing_or_invalid_session_raises(home_dir: Path, workdir: Path) -> None:
    store = SessionStore()
    with pytest.raises(SessionError, match="未找到会话"):
        store.delete("20260101-000000-abcdef")
    with pytest.raises(SessionError, match="会话 ID 无效"):
        store.delete("../../etc/passwd")


def test_session_summary_record_roundtrip(home_dir: Path, workdir: Path) -> None:
    store = SessionStore()
    session = store.create(cwd=workdir, workspace_extra_dirs=[], model="m")
    session.append_user_message("早期问题")
    session.append_assistant_message("早期回答")
    summary = session.append_summary(
        content="早期摘要内容", replaced_until="2026-01-01T00:00:00+00:00"
    )

    assert summary.content == "早期摘要内容"
    assert summary.replaced_until == "2026-01-01T00:00:00+00:00"

    lines = session.path.read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    assert records[-1]["type"] == "summary"
    assert records[-1]["content"] == "早期摘要内容"
    assert records[-1]["replaced_until"] == "2026-01-01T00:00:00+00:00"
    assert "ts" in records[-1]

    loaded = store.load(session.meta.id)
    assert loaded.records == session.records
    loaded_summary = loaded.records[-1]
    assert isinstance(loaded_summary, SummaryRecord)
    assert loaded_summary.content == "早期摘要内容"
    assert loaded_summary.replaced_until == "2026-01-01T00:00:00+00:00"


def test_session_summary_record_invalid_fields_raise_session_error(
    home_dir: Path, workdir: Path
) -> None:
    store = SessionStore()
    store.directory.mkdir(parents=True, exist_ok=True)
    path = store.directory / "20260101-000000-abcdef.jsonl"
    meta_line = (
        '{"type":"session_meta","id":"20260101-000000-abcdef","cwd":"/x",'
        '"workspace_extra_dirs":[],"model":"m","created_at":"t"}'
    )
    base = {
        "type": "summary",
        "content": "摘要",
        "replaced_until": "t",
        "ts": "t",
    }
    invalid_records = [
        {key: value for key, value in base.items() if key != "content"},
        {key: value for key, value in base.items() if key != "replaced_until"},
        {**base, "content": 3},
        {**base, "replaced_until": None},
        {key: value for key, value in base.items() if key != "ts"},
    ]
    for record in invalid_records:
        path.write_text(f"{meta_line}\n{json.dumps(record)}\n", encoding="utf-8")
        with pytest.raises(SessionError):
            store.load("20260101-000000-abcdef")
