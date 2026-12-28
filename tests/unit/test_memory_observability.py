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
from jackagent.core.memory import (
    BANK_SOURCE_LABELS,
    MemoryCapabilityReport,
    MemoryDiagnostics,
    MemoryService,
    resolve_bank,
)
from jackagent.core.memory_retention import (
    REASON_CREDENTIAL,
    REASON_NO_DURABLE_CONTENT,
    REASON_TOO_LONG,
    plan_retention,
)
from jackagent.core.session import MemoryRecallRecord, MemoryRetainRecord, SessionStore
from jackagent.security.policy import ApprovalChoice, ApprovalRequest
from jackagent.security.trust import remember_project_trust
from tests.unit.fakes import FakeHindsightClient, FakeProviderError, ScriptedChatModel

runner = CliRunner()


def _patch_memory(monkeypatch: pytest.MonkeyPatch, fake_client: Any) -> None:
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
    files_after_complete = _session_files(home_dir)
    assert len(files_after_complete) == 1

    fake_client.recall_items = [
        _recall_item(memory_id="m2", text="项目测试用 pytest", tags=None, mentioned_at=None)
    ]
    _patch_model(monkeypatch, ScriptedChatModel(script=[AIMessage(content="已回答")]))
    partial = runner.invoke(app, ["第二个问题"])
    assert partial.exit_code == 0

    session_paths = _session_files(home_dir)
    assert len(session_paths) == 2
    partial_path = next(path for path in session_paths if path not in files_after_complete)
    complete_path = files_after_complete[0]
    complete_records = _session_lines(complete_path)
    full_recall = next(record for record in complete_records if record["type"] == "memory_recall")
    assert full_recall["hits"] == 1
    assert full_recall["provenance_available"] is True
    assert full_recall["provenance_missing"] == 0

    partial_records = _session_lines(partial_path)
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


class _FailOnNthRetain:
    def __init__(self, inner: FakeHindsightClient, fail_on: int) -> None:
        self._inner = inner
        self._fail_on = fail_on
        self._calls = 0

    def retain(self, **kwargs: Any) -> Any:
        self._calls += 1
        if self._calls == self._fail_on:
            raise RuntimeError("第二次写入失败")
        return self._inner.retain(**kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def _disable_memory_auto(workdir: Path) -> None:
    _write_trusted(
        workdir / ".jackagent" / "config.toml",
        "[memory]\nauto_recall = false\nauto_retain = false\n",
    )


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _write_trusted(path: Path, text: str) -> Path:
    written = _write(path, text)
    remember_project_trust(written)
    return written


def _retain_tool_call(call_id: str, content: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "hindsight_retain",
                "args": {"content": content},
                "id": call_id,
                "type": "tool_call",
            }
        ],
    )


def _patch_approval(
    monkeypatch: pytest.MonkeyPatch,
    choices: list[ApprovalChoice],
) -> list[ApprovalRequest]:
    asked: list[ApprovalRequest] = []
    remaining = iter(choices)

    def make_callback() -> Any:
        def approve(request: ApprovalRequest) -> ApprovalChoice:
            asked.append(request)
            return next(remaining)

        return approve

    monkeypatch.setattr(cli_module, "_make_approval_callback", make_callback)
    return asked


def test_rejected_retention_is_audited_without_content(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    turn_text = "帮我在 /tmp/demo 修一下这个 bug。"
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    fake_client = FakeHindsightClient()
    _patch_memory(monkeypatch, fake_client)
    _patch_model(monkeypatch, ScriptedChatModel(script=[AIMessage(content="好的")]))

    result = runner.invoke(app, [turn_text])

    assert result.exit_code == 0
    assert fake_client.stored == []
    records = _session_lines(_session_files(home_dir)[0])
    retain = next(record for record in records if record["type"] == "memory_retain")
    assert retain["outcome"] == "rejected"
    assert retain["reason"] == REASON_NO_DURABLE_CONTENT
    assert retain["candidate_count"] == 1
    assert retain["retained_count"] == 0
    assert retain["discarded_count"] == 1
    assert retain["chars"] == 0
    assert "operation_id" not in retain
    assert all(turn_text not in str(value) for value in retain.values())

    spans = _memory_spans(home_dir, "retain")
    assert len(spans) == 1
    assert spans[0]["outcome"] == "rejected"
    assert spans[0]["reason"] == REASON_NO_DURABLE_CONTENT
    assert spans[0]["candidate_count"] == 1
    assert spans[0]["retained_count"] == 0
    assert spans[0]["discarded_count"] == 1


def test_unavailable_retention_is_audited_with_partial_counts(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    fake_client = FakeHindsightClient()
    _patch_memory(monkeypatch, _FailOnNthRetain(fake_client, fail_on=2))
    _patch_model(monkeypatch, ScriptedChatModel(script=[AIMessage(content="已完成")]))

    result = runner.invoke(app, ["我偏好使用 uv。项目测试用 pytest。", "--output-format", "json"])

    assert result.exit_code == 0
    first_fact = "用户偏好使用 uv"
    assert fake_client.stored == [first_fact]
    events = [json.loads(line) for line in result.stdout.splitlines()]
    warning_index = next(
        index for index, event in enumerate(events) if event["type"] == "memory_warning"
    )
    turn_end_index = next(
        index for index, event in enumerate(events) if event["type"] == "turn_end"
    )
    assert warning_index > turn_end_index

    records = _session_lines(_session_files(home_dir)[0])
    retain = next(record for record in records if record["type"] == "memory_retain")
    assert retain["outcome"] == "unavailable"
    assert retain["candidate_count"] == 2
    assert retain["retained_count"] == 1
    assert retain["discarded_count"] == 1
    assert retain["chars"] == len(first_fact)
    assert "operation_id" not in retain
    assert "reason" not in retain

    spans = _memory_spans(home_dir, "retain")
    assert len(spans) == 1
    assert spans[0]["ok"] is False
    assert spans[0]["outcome"] == "unavailable"
    assert spans[0]["candidate_count"] == 2
    assert spans[0]["retained_count"] == 1
    assert spans[0]["discarded_count"] == 1


def test_hindsight_retain_payload_exposes_retention_counts(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    _disable_memory_auto(workdir)
    fake_client = FakeHindsightClient()
    _patch_memory(monkeypatch, fake_client)
    _patch_model(
        monkeypatch,
        ScriptedChatModel(
            script=[_retain_tool_call("c1", "用户偏好 uv"), AIMessage(content="已记录")]
        ),
    )
    _patch_approval(monkeypatch, [ApprovalChoice.ALLOW])

    accepted = runner.invoke(app, ["记住我偏好 uv", "--output-format", "json"])

    assert accepted.exit_code == 0
    files_after_accepted = _session_files(home_dir)
    assert len(files_after_accepted) == 1
    accepted_records = _session_lines(files_after_accepted[0])
    accepted_payload = json.loads(
        next(record for record in accepted_records if record["type"] == "tool_result")["content"]
    )
    assert accepted_payload["ok"] is True
    assert accepted_payload["operation_id"] == "op-1"
    assert accepted_payload["chars"] == len("用户偏好 uv")
    assert accepted_payload["candidate_count"] == 1
    assert accepted_payload["retained_count"] == 1
    assert accepted_payload["discarded_count"] == 0

    _patch_model(
        monkeypatch,
        ScriptedChatModel(
            script=[
                _retain_tool_call("c2", "我的数据库密码是 hunter2"),
                AIMessage(content="未记录"),
            ]
        ),
    )
    _patch_approval(monkeypatch, [ApprovalChoice.ALLOW])

    rejected = runner.invoke(app, ["帮我记住凭据", "--output-format", "json"])

    assert rejected.exit_code == 0
    files_after_rejected = _session_files(home_dir)
    assert len(files_after_rejected) == 2
    rejected_path = next(path for path in files_after_rejected if path not in files_after_accepted)
    rejected_records = _session_lines(rejected_path)
    rejected_payload = json.loads(
        next(record for record in rejected_records if record["type"] == "tool_result")["content"]
    )
    assert rejected_payload["ok"] is False
    assert rejected_payload["error"] == "content_rejected"
    assert rejected_payload["reason"] == REASON_CREDENTIAL
    assert rejected_payload["candidate_count"] == 1
    assert rejected_payload["retained_count"] == 0
    assert rejected_payload["discarded_count"] == 1
    assert fake_client.stored == ["用户偏好 uv"]
    assert "hunter2" not in json.dumps(rejected_payload, ensure_ascii=False)


def _diagnose_service(client: FakeHindsightClient, workdir: Path) -> MemoryService:
    return MemoryService(MemoryConfig(), workdir, client=client, warn=lambda _message: None)


def test_diagnose_reports_connection_bank_identity_and_capabilities(workdir: Path) -> None:
    fake_client = FakeHindsightClient()
    service = _diagnose_service(fake_client, workdir)

    report = service.diagnose()

    assert isinstance(report, MemoryDiagnostics)
    assert isinstance(report.capabilities, MemoryCapabilityReport)
    assert report.connection.ok is True
    assert report.connection.version == "1.0.0"
    assert report.bank_identity.bank_id == resolve_bank("auto", workdir)
    assert report.bank_identity.source == "workspace"
    assert BANK_SOURCE_LABELS[report.bank_identity.source] == "Workspace 派生"
    assert report.bank.exists is True
    assert report.capabilities.list_search == "runtime_proven"
    assert report.capabilities.destructive == "adapter_supported"
    assert len(fake_client.list_memories_calls) == 1
    probe = fake_client.list_memories_calls[0]
    assert probe["limit"] == 1
    assert probe["offset"] == 0
    assert probe["state"] == "valid"
    assert fake_client.update_memory_calls == []
    assert fake_client.delete_bank_calls == []


def test_diagnose_classifies_unsupported_and_unknown_capabilities(workdir: Path) -> None:
    unsupported_client = FakeHindsightClient()
    unsupported_client.fail_list_memories = FakeProviderError("method not allowed", status=405)
    unsupported = _diagnose_service(unsupported_client, workdir).diagnose()
    assert unsupported.connection.ok is True
    assert unsupported.capabilities.list_search == "unsupported"
    assert unsupported.capabilities.destructive == "adapter_supported"

    not_impl_client = FakeHindsightClient()
    not_impl_client.fail_list_memories = NotImplementedError("list not implemented")
    not_impl = _diagnose_service(not_impl_client, workdir).diagnose()
    assert not_impl.capabilities.list_search == "unsupported"

    unknown_client = FakeHindsightClient()
    unknown_client.fail_list_memories = RuntimeError("connection refused")
    unknown = _diagnose_service(unknown_client, workdir).diagnose()
    assert unknown.capabilities.list_search == "unknown"
    assert unknown.capabilities.detail == "provider_unavailable"

    for client in (unsupported_client, not_impl_client, unknown_client):
        assert client.list_memories_calls[-1]["limit"] == 1
        assert client.get_memory_calls == []
        assert client.update_memory_calls == []
        assert client.delete_bank_calls == []


def test_diagnose_survives_unreachable_service(workdir: Path) -> None:
    unreachable_client = FakeHindsightClient()
    unreachable_client.fail_version = RuntimeError("connection refused")
    service = _diagnose_service(unreachable_client, workdir)

    report = service.diagnose()

    assert report.connection.ok is False
    assert report.connection.version is None
    assert report.bank_identity.bank_id == resolve_bank("auto", workdir)
    assert report.capabilities.list_search == "unknown"
    assert report.capabilities.destructive == "adapter_supported"
    assert unreachable_client.list_memories_calls == []
    assert unreachable_client.update_memory_calls == []
    assert unreachable_client.delete_bank_calls == []


def _patch_doctor_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    def ok_probe(model: BaseChatModel, env_var: str) -> None:
        return None

    monkeypatch.setattr(cli_module, "probe_connectivity", ok_probe)
    monkeypatch.setattr(cli_module, "probe_tool_calling", ok_probe)


def _memory_doctor_lines(stdout: str) -> list[str]:
    keys = ("长期记忆", "Bank 身份", "Hindsight 服务", "Bank 状态", "治理能力", "Memory 降级")
    statuses = ("[OK]", "[WARN]", "[FAIL]")
    return [
        line
        for line in stdout.splitlines()
        if any(line.startswith(f"{status} {key}") for status in statuses for key in keys)
    ]


def test_doctor_reports_separate_memory_states(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    fake_client = FakeHindsightClient()
    _patch_memory(monkeypatch, fake_client)
    _patch_model(monkeypatch, ScriptedChatModel(script=[]))
    _patch_doctor_probes(monkeypatch)

    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 0, result.output
    assert "[FAIL]" not in result.stdout
    rows = _memory_doctor_lines(result.stdout)
    assert len(rows) == 6
    bank = resolve_bank("auto", workdir)
    assert rows[0].startswith("[OK] 长期记忆：Hindsight 已连接（API 1.0.0），Memory Bank ")
    assert rows[0].endswith("正常")
    assert rows[1] == f"[OK] Bank 身份：{bank}（Workspace 派生）"
    assert rows[2] == "[OK] Hindsight 服务：可达（API 1.0.0）"
    assert rows[3] == "[OK] Bank 状态：正常"
    assert rows[4] == "[OK] 治理能力：列表/搜索已在线验证；删除/清空为适配器支持，未在线验证"
    assert rows[5] == "[OK] Memory 降级：未触发"
    assert fake_client.list_memories_calls[0]["limit"] == 1
    assert fake_client.get_memory_calls == []
    assert fake_client.update_memory_calls == []
    assert fake_client.delete_bank_calls == []


def test_doctor_memory_degradation_is_warn_only(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    fake_client = FakeHindsightClient()
    fake_client.fail_version = RuntimeError("connection refused")
    fake_client.bank_error = RuntimeError("connection refused")
    _patch_memory(monkeypatch, fake_client)
    _patch_model(monkeypatch, ScriptedChatModel(script=[]))
    _patch_doctor_probes(monkeypatch)

    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 0, result.output
    assert "[FAIL]" not in result.stdout
    rows = _memory_doctor_lines(result.stdout)
    assert len(rows) == 6
    bank = resolve_bank("auto", workdir)
    base_url = MemoryConfig().base_url
    assert rows[0] == (
        f"[WARN] 长期记忆：Hindsight 不可达（{base_url}）：connection refused；不影响对话"
    )
    assert rows[1] == f"[OK] Bank 身份：{bank}（Workspace 派生）"
    assert rows[2] == f"[WARN] Hindsight 服务：不可达（{base_url}）：connection refused；不影响对话"
    assert rows[3] == "[WARN] Bank 状态：未知：connection refused"
    assert (
        rows[4]
        == "[WARN] 治理能力：列表/搜索支持未确认：服务不可达，列表探测未执行：connection refused"
    )
    assert rows[5] == "[WARN] Memory 降级：Hindsight 不可达，recall/retain 将降级跳过，对话继续"
    assert fake_client.list_memories_calls == []


def test_doctor_memory_disabled_rows_are_unchecked(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    fake_client = FakeHindsightClient()
    _patch_memory(monkeypatch, fake_client)
    _patch_model(monkeypatch, ScriptedChatModel(script=[]))
    _patch_doctor_probes(monkeypatch)
    _write_trusted(workdir / ".jackagent" / "config.toml", "[memory]\nenabled = false\n")

    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 0, result.output
    assert "[FAIL]" not in result.stdout
    rows = _memory_doctor_lines(result.stdout)
    assert len(rows) == 6
    bank = resolve_bank("auto", workdir)
    assert rows[0] == "[OK] 长期记忆：未启用"
    assert rows[1] == f"[OK] Bank 身份：{bank}（Workspace 派生）"
    assert rows[2] == "[OK] Hindsight 服务：未启用（未检查）"
    assert rows[3] == "[OK] Bank 状态：未启用（未检查）"
    assert rows[4] == "[OK] 治理能力：未启用（未检查）"
    assert rows[5] == "[OK] Memory 降级：未启用（未检查）"
    assert fake_client.list_memories_calls == []


def _patch_counting_memory(
    monkeypatch: pytest.MonkeyPatch,
    fake_client: FakeHindsightClient,
) -> list[MemoryService]:
    constructed: list[MemoryService] = []

    def factory(
        config: MemoryConfig,
        workspace: Path,
        *,
        client: Any = None,
        warn: Any = None,
        timeout: float = 10.0,
    ) -> MemoryService:
        service = MemoryService(config, workspace, client=fake_client, warn=warn, timeout=timeout)
        constructed.append(service)
        return service

    monkeypatch.setattr(cli_module, "MemoryService", factory)
    return constructed


def _all_session_records(home_dir: Path) -> list[dict[str, Any]]:
    return [record for path in _session_files(home_dir) for record in _session_lines(path)]


def test_memory_cli_surface_remains_backward_compatible(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    fake_client = FakeHindsightClient()
    _patch_memory(monkeypatch, fake_client)
    _patch_doctor_probes(monkeypatch)
    bank = resolve_bank("auto", workdir)
    base_url = MemoryConfig().base_url

    status = runner.invoke(app, ["memory", "status"])

    assert status.exit_code == 0, status.output
    assert "长期记忆：已启用（provider = hindsight）" in status.stdout
    assert f"服务地址：{base_url}" in status.stdout
    assert f"Memory Bank：{bank}" in status.stdout
    assert "Bank 来源：Workspace 派生" in status.stdout
    assert "连接状态：已连接（API 1.0.0）" in status.stdout
    assert f"Bank 状态：正常（{bank}）" in status.stdout

    fake_client.memory_units = [
        SimpleNamespace(
            id="memory-1",
            text="用户偏好使用 uv 管理依赖",
            tags=["source:chat"],
            mentioned_at="2026-01-01T00:00:00+00:00",
            document_id="document-1",
            state="valid",
        )
    ]
    search_hit = runner.invoke(app, ["memory", "search", "uv"])

    assert search_hit.exit_code == 0, search_hit.output
    assert "找到 1 条相关记忆：" in search_hit.stdout
    assert (
        "[memory id=memory-1 source=chat time=2026-01-01T00:00:00+00:00] 用户偏好使用 uv 管理依赖"
        in search_hit.stdout
    )

    fake_client.memory_units = []
    search_zero = runner.invoke(app, ["memory", "search", "uv"])

    assert search_zero.exit_code == 0, search_zero.output
    assert f"Memory Bank：{bank}" in search_zero.stdout
    assert "未找到相关记忆。" in search_zero.stdout

    _patch_model(monkeypatch, ScriptedChatModel(script=[AIMessage(content="已完成")]))
    one_shot = runner.invoke(app, ["我偏好使用 uv。", "--no-memory"])

    assert one_shot.exit_code == 0, one_shot.output
    assert fake_client.recall_calls == []
    assert fake_client.retain_calls == []
    assert all(
        record["type"] not in {"memory_recall", "memory_retain"}
        for record in _all_session_records(home_dir)
    )

    doctor = runner.invoke(app, ["doctor"])

    assert doctor.exit_code == 0, doctor.output
    rows = _memory_doctor_lines(doctor.stdout)
    assert len(rows) == 6
    assert rows[0].startswith("[OK] 长期记忆：Hindsight 已连接（API 1.0.0），Memory Bank ")
    assert rows[0].endswith("正常")
    assert rows[1] == f"[OK] Bank 身份：{bank}（Workspace 派生）"


def test_no_memory_flag_skips_memory_service_construction(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    fake_client = FakeHindsightClient()
    constructed = _patch_counting_memory(monkeypatch, fake_client)
    _patch_model(monkeypatch, ScriptedChatModel(script=[AIMessage(content="已完成")]))

    result = runner.invoke(app, ["我偏好使用 uv。", "--no-memory"])

    assert result.exit_code == 0, result.output
    assert constructed == []
    assert fake_client.recall_calls == []
    assert fake_client.retain_calls == []
    assert all(
        record["type"] not in {"memory_recall", "memory_retain"}
        for record in _all_session_records(home_dir)
    )
    assert resolve_bank("auto", workdir)
