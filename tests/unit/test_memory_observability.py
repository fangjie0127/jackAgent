from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from typer.testing import CliRunner

from jackagent import cli as cli_module
from jackagent.cli import app
from jackagent.config import MemoryConfig, ModelConfig
from jackagent.core.memory import MemoryService
from jackagent.core.memory_retention import (
    REASON_CREDENTIAL,
    REASON_NO_DURABLE_CONTENT,
    REASON_TOO_LONG,
    plan_retention,
)
from jackagent.core.session import MemoryRecallRecord, MemoryRetainRecord, SessionStore
from tests.unit.fakes import FakeHindsightClient, ScriptedChatModel

runner = CliRunner()


def _patch_memory(monkeypatch: pytest.MonkeyPatch, fake_client: FakeHindsightClient) -> None:
    def factory(
        config: MemoryConfig,
        workspace: Path,
        *,
        client: Any = None,
        warn: Any = None,
        timeout: float = 10.0,
    ) -> MemoryService:
        return MemoryService(config, workspace, client=fake_client, warn=warn, timeout=timeout)

    monkeypatch.setattr(cli_module, "MemoryService", factory)


def _patch_model(monkeypatch: pytest.MonkeyPatch, fake: ScriptedChatModel) -> None:
    def fake_build(model_config: ModelConfig, api_key: str, model_name: str) -> BaseChatModel:
        return fake

    monkeypatch.setattr(cli_module, "build_chat_model", fake_build)


def _session_files(home_dir: Path) -> list[Path]:
    sessions_dir = home_dir / ".jackagent" / "sessions"
    return sorted(sessions_dir.glob("*.jsonl"))


def _session_lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _trace_files(home_dir: Path) -> list[Path]:
    return sorted((home_dir / ".jackagent" / "traces").glob("*.jsonl"))


def _trace_lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _memory_spans(home_dir: Path, name: str) -> list[dict[str, Any]]:
    traces = [line for path in _trace_files(home_dir) for line in _trace_lines(path)]
    return [line for line in traces if line.get("span") == "memory" and line.get("name") == name]


def test_retention_metrics_are_audited(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    fake_client = FakeHindsightClient()
    _patch_memory(monkeypatch, fake_client)
    _patch_model(monkeypatch, ScriptedChatModel(script=[AIMessage(content="已完成")]))

    result = runner.invoke(app, ["我偏好使用 uv 管理依赖。帮我在 /tmp/demo 修一下这个 bug。"])

    assert result.exit_code == 0
    assert "已完成" in result.stdout
    assert fake_client.stored == ["用户偏好使用 uv 管理依赖"]
    records = _session_lines(_session_files(home_dir)[0])
    retain = next(record for record in records if record["type"] == "memory_retain")
    assert retain["outcome"] == "accepted"
    assert retain["candidate_count"] == 2
    assert retain["retained_count"] == 1
    assert retain["discarded_count"] == 1
    assert retain["chars"] == len(fake_client.stored[0])
    assert "reason" not in retain

    spans = _memory_spans(home_dir, "retain")
    assert len(spans) == 1
    span = spans[0]
    assert span["outcome"] == "accepted"
    assert span["candidate_count"] == 2
    assert span["retained_count"] == 1
    assert span["discarded_count"] == 1
    assert span["chars"] == retain["chars"]
    assert span["bank"] == retain["bank"]


def test_plan_retention_counts_candidates_per_path() -> None:
    multi = plan_retention(
        "我偏好使用 uv。项目测试用 pytest。",
        mode="durable",
        source="chat",
        max_retain_chars=4096,
        max_fact_chars=512,
    )
    assert multi.outcome == "accepted"
    assert multi.candidate_count == 2
    assert multi.retained_count == 2
    assert multi.discarded_count == 0

    no_durable = plan_retention(
        "帮我在 /tmp/demo 修一下这个 bug。",
        mode="durable",
        source="chat",
        max_retain_chars=4096,
        max_fact_chars=512,
    )
    assert no_durable.outcome == "rejected"
    assert no_durable.reason == REASON_NO_DURABLE_CONTENT
    assert no_durable.candidate_count == 1
    assert no_durable.retained_count == 0
    assert no_durable.discarded_count == 1

    oversized = plan_retention(
        "项目使用 uv。" + "细节" * 4096,
        mode="durable",
        source="chat",
        max_retain_chars=4096,
        max_fact_chars=512,
    )
    assert oversized.outcome == "rejected"
    assert oversized.reason == REASON_TOO_LONG
    assert oversized.candidate_count == 1
    assert oversized.discarded_count == 1

    credential = plan_retention(
        "我的 API token 是 sk-abcdef123456",
        mode="durable",
        source="chat",
        max_retain_chars=4096,
        max_fact_chars=512,
    )
    assert credential.outcome == "rejected"
    assert credential.reason == REASON_CREDENTIAL
    assert credential.candidate_count == 1

    empty = plan_retention(
        "   ",
        mode="durable",
        source="chat",
        max_retain_chars=4096,
        max_fact_chars=512,
    )
    assert empty.outcome == "rejected"
    assert empty.reason == REASON_NO_DURABLE_CONTENT
    assert empty.candidate_count == 1

    remember = plan_retention(
        "记住：我的部署服务器是 deploy.example.com",
        mode="durable",
        source="chat",
        max_retain_chars=4096,
        max_fact_chars=512,
    )
    assert remember.outcome == "accepted"
    assert remember.source == "user"
    assert remember.candidate_count == 1
    assert remember.retained_count == 1
    assert remember.discarded_count == 0

    model = plan_retention(
        "用户偏好使用 uv 管理依赖",
        mode="durable",
        source="model",
        max_retain_chars=4096,
        max_fact_chars=512,
    )
    assert model.outcome == "accepted"
    assert model.source == "model"
    assert model.candidate_count == 1
    assert model.retained_count == 1

    raw_debug = plan_retention(
        "用户：我的 key 是 sk-1234567890abcdef\n助手：收到，已记下。",
        mode="raw_debug",
        source="chat",
        max_retain_chars=4096,
        max_fact_chars=512,
    )
    assert raw_debug.outcome == "accepted"
    assert raw_debug.source == "raw_debug"
    assert raw_debug.candidate_count == 1
    assert raw_debug.retained_count == 1


def test_memory_retain_record_round_trips_old_and_new_lines(home_dir: Path, workdir: Path) -> None:
    store = SessionStore()
    session = store.create(cwd=workdir, workspace_extra_dirs=[], model="m")
    old_line = {
        "type": "memory_retain",
        "bank": "legacy-bank",
        "chars": 42,
        "ts": "2025-01-01T00:00:00+00:00",
    }
    with session.path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(old_line, ensure_ascii=False) + "\n")

    loaded = store.load(session.meta.id)
    old_record = next(record for record in loaded.records if isinstance(record, MemoryRetainRecord))
    assert old_record.bank == "legacy-bank"
    assert old_record.chars == 42
    assert old_record.outcome == "accepted"
    assert old_record.candidate_count == 0
    assert old_record.retained_count == 0
    assert old_record.discarded_count == 0
    assert old_record.reason is None

    loaded.append_memory_retain(
        bank="jackagent-abc",
        chars=30,
        operation_id="op-9",
        candidate_count=3,
        retained_count=1,
        discarded_count=2,
    )

    reloaded = store.load(session.meta.id)
    retain_records = [
        record for record in reloaded.records if isinstance(record, MemoryRetainRecord)
    ]
    assert len(retain_records) == 2
    new_record = retain_records[-1]
    assert new_record.candidate_count == 3
    assert new_record.retained_count == 1
    assert new_record.discarded_count == 2
    assert new_record.outcome == "accepted"
    assert new_record.operation_id == "op-9"
    serialized = _session_lines(reloaded.path)[-1]
    assert serialized["candidate_count"] == 3
    assert serialized["retained_count"] == 1
    assert serialized["discarded_count"] == 2
    assert serialized["outcome"] == "accepted"
    assert "reason" not in serialized


def _recall_item(
    *,
    memory_id: str,
    text: str,
    tags: list[str] | None,
    mentioned_at: str | None,
) -> Any:
    return SimpleNamespace(
        id=memory_id,
        text=text,
        tags=tags,
        mentioned_at=mentioned_at,
        document_id=f"doc-{memory_id}",
    )


def test_recall_metrics_and_provenance_are_audited(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    fake_client = FakeHindsightClient()
    _patch_memory(monkeypatch, fake_client)
    _patch_model(monkeypatch, ScriptedChatModel(script=[AIMessage(content="已回答")]))

    fake_client.recall_items = [
        _recall_item(
            memory_id="m1",
            text="用户偏好使用 uv 管理依赖",
            tags=["source:chat"],
            mentioned_at="2026-01-01T00:00:00+00:00",
        )
    ]
    complete = runner.invoke(app, ["第一个问题"])
    assert complete.exit_code == 0

    fake_client.recall_items = [
        _recall_item(memory_id="m2", text="项目测试用 pytest", tags=None, mentioned_at=None)
    ]
    _patch_model(monkeypatch, ScriptedChatModel(script=[AIMessage(content="已回答")]))
    partial = runner.invoke(app, ["第二个问题"])
    assert partial.exit_code == 0

    session_paths = _session_files(home_dir)
    assert len(session_paths) == 2
    complete_records = _session_lines(session_paths[0])
    full_recall = next(record for record in complete_records if record["type"] == "memory_recall")
    assert full_recall["hits"] == 1
    assert full_recall["provenance_available"] is True
    assert full_recall["provenance_missing"] == 0

    partial_records = _session_lines(session_paths[1])
    partial_recall = next(record for record in partial_records if record["type"] == "memory_recall")
    assert partial_recall["hits"] == 1
    assert partial_recall["provenance_available"] is False
    assert partial_recall["provenance_missing"] == 1

    recall_spans = _memory_spans(home_dir, "recall")
    assert len(recall_spans) == 2
    complete_session_id = complete_records[0]["id"]
    partial_session_id = partial_records[0]["id"]
    complete_span = next(span for span in recall_spans if span["session_id"] == complete_session_id)
    assert complete_span["provenance_available"] is True
    assert complete_span["provenance_missing"] == 0
    assert complete_span["hits"] == full_recall["hits"]
    assert complete_span["injected_chars"] == full_recall["injected_chars"]
    partial_span = next(span for span in recall_spans if span["session_id"] == partial_session_id)
    assert partial_span["provenance_available"] is False
    assert partial_span["provenance_missing"] == 1
    assert partial_span["hits"] == partial_recall["hits"]
    assert partial_span["injected_chars"] == partial_recall["injected_chars"]


def test_zero_hit_recall_is_not_degraded(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    fake_client = FakeHindsightClient()
    fake_client.results = []
    _patch_memory(monkeypatch, fake_client)
    _patch_model(monkeypatch, ScriptedChatModel(script=[AIMessage(content="正常回答")]))

    result = runner.invoke(app, ["你好", "--output-format", "json"])

    assert result.exit_code == 0
    events = [json.loads(line) for line in result.stdout.splitlines()]
    assert all(event["type"] != "memory_warning" for event in events)
    assert events[-1]["type"] == "turn_end"
    records = _session_lines(_session_files(home_dir)[0])
    recall = next(record for record in records if record["type"] == "memory_recall")
    assert recall["hits"] == 0
    assert recall["provenance_available"] is True
    assert recall["provenance_missing"] == 0
    spans = _memory_spans(home_dir, "recall")
    assert len(spans) == 1
    assert spans[0]["ok"] is True
    assert spans[0]["hits"] == 0
    assert spans[0]["provenance_available"] is True
    assert spans[0]["provenance_missing"] == 0


def test_memory_recall_record_round_trips_old_and_new_lines(home_dir: Path, workdir: Path) -> None:
    store = SessionStore()
    session = store.create(cwd=workdir, workspace_extra_dirs=[], model="m")
    old_line = {
        "type": "memory_recall",
        "bank": "legacy-bank",
        "query": "旧问题",
        "hits": 3,
        "injected_chars": 128,
        "ts": "2025-01-01T00:00:00+00:00",
    }
    with session.path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(old_line, ensure_ascii=False) + "\n")

    loaded = store.load(session.meta.id)
    old_record = next(record for record in loaded.records if isinstance(record, MemoryRecallRecord))
    assert old_record.hits == 3
    assert old_record.provenance_available is True
    assert old_record.provenance_missing == 0

    loaded.append_memory_recall(
        bank="jackagent-abc",
        query="新问题",
        hits=2,
        injected_chars=64,
        provenance_available=False,
        provenance_missing=1,
    )

    reloaded = store.load(session.meta.id)
    recall_records = [
        record for record in reloaded.records if isinstance(record, MemoryRecallRecord)
    ]
    assert len(recall_records) == 2
    new_record = recall_records[-1]
    assert new_record.query == "新问题"
    assert new_record.provenance_available is False
    assert new_record.provenance_missing == 1
    serialized = _session_lines(reloaded.path)[-1]
    assert serialized["provenance_available"] is False
    assert serialized["provenance_missing"] == 1
