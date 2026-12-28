from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

from jackagent import cli as cli_module
from jackagent.cli import ExitCode, app
from jackagent.config import MemoryConfig
from jackagent.core.memory import MemoryService, resolve_bank
from jackagent.core.memory_governance import (
    MEMORY_INVALIDATION_REASON,
    MemoryDeleteResult,
    MemoryGovernanceValidationError,
    MemoryInvalidationRequest,
)
from jackagent.core.session import MemoryDeleteRecord, MemoryPurgeRecord, Session, SessionStore
from tests.unit.fakes import FakeHindsightClient, FakeNotFoundError, FakeProviderError

runner = CliRunner()


def _patch_memory(monkeypatch: pytest.MonkeyPatch, fake_client: FakeHindsightClient) -> None:
    def factory(
        config: MemoryConfig,
        workspace: Path,
        *,
        client: FakeHindsightClient | None = None,
        warn: Any = None,
        timeout: float = 10.0,
    ) -> MemoryService:
        return MemoryService(config, workspace, client=fake_client, warn=warn, timeout=timeout)

    monkeypatch.setattr(cli_module, "MemoryService", factory)


def _memory_unit(
    memory_id: str,
    text: str,
    *,
    document_id: str | None = None,
    state: str = "valid",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=memory_id,
        text=text,
        tags=["source:chat"],
        mentioned_at="2026-01-01T00:00:00+00:00",
        document_id=document_id,
        state=state,
    )


def _delete_client(
    *,
    memory_id: str = "memory-1",
    document_id: str = "document-1",
    memory_unit_count: int = 1,
) -> FakeHindsightClient:
    client = FakeHindsightClient()
    client.memories = {
        memory_id: _memory_unit(memory_id, "first fact", document_id=document_id),
        "memory-sibling": _memory_unit("memory-sibling", "sibling fact", document_id=document_id),
    }
    client.documents = {
        document_id: SimpleNamespace(id=document_id, memory_unit_count=memory_unit_count)
    }
    client.delete_document_response = SimpleNamespace(
        success=True,
        document_id=document_id,
        memory_units_deleted=memory_unit_count,
    )
    return client


def test_memory_list_reports_bank_total_id_source_time_preview(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    client = FakeHindsightClient()
    client.memory_units = [
        _memory_unit("memory-1", "first fact", document_id="document-1"),
        _memory_unit("memory-2", "second fact", document_id="document-2"),
    ]
    _patch_memory(monkeypatch, client)

    result = runner.invoke(app, ["memory", "list", "--limit", "1", "--offset", "1"])

    bank = resolve_bank("auto", workdir)
    assert result.exit_code == ExitCode.OK
    assert f"Memory Bank：{bank}" in result.stdout
    assert "共 2 条记忆（显示 1 条）：" in result.stdout
    assert (
        "[id=memory-2 source=chat time=2026-01-01T00:00:00+00:00 document=document-2]"
        in result.stdout
    )
    assert "second fact" in result.stdout
    assert client.list_memories_calls == [
        {"bank_id": bank, "search_query": None, "limit": 1, "offset": 1, "state": "valid"}
    ]
    assert client.closed is True


def test_memory_list_redacts_secret_shaped_preview(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    client = FakeHindsightClient()
    client.memory_units = [_memory_unit("memory-secret", "token sk-abcdefghijklmnop")]
    _patch_memory(monkeypatch, client)

    result = runner.invoke(app, ["memory", "list"])

    assert result.exit_code == ExitCode.OK
    assert "sk-abcdefghijklmnop" not in result.stdout
    assert "token ***" in result.stdout


def test_memory_list_redacts_secret_and_control_shaped_provenance(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    client = FakeHindsightClient()
    client.memory_units = [
        _memory_unit(
            "memory-sk-abcdefghijklmnop",
            "first fact",
        )
    ]
    client.memory_units[0].tags = ["source:sk-abcdefghijklmnop\r\nbadge"]
    client.memory_units[0].mentioned_at = "2026-01-01T00:00:00+00:00\r\nbadge"
    client.memory_units[0].document_id = "document-sk-abcdefghijklmnop"
    _patch_memory(monkeypatch, client)

    result = runner.invoke(app, ["memory", "list"])

    assert result.exit_code == ExitCode.OK
    assert "sk-abcdefghijklmnop" not in result.stdout
    assert "\r" not in result.stdout
    assert "***" in result.stdout


def test_memory_list_rejects_negative_total_as_malformed(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    client = FakeHindsightClient()
    client.list_memories_response = SimpleNamespace(
        items=[],
        total=-1,
        limit=200,
        offset=0,
    )
    _patch_memory(monkeypatch, client)

    result = runner.invoke(app, ["memory", "list", "--limit", "200"])

    assert result.exit_code == ExitCode.ERROR
    assert "provider_response_malformed" in result.stdout
    assert "共 -1 条记忆" not in result.stdout


def test_memory_list_rejects_malformed_document_id_as_malformed(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    client = FakeHindsightClient()
    client.memory_units = [_memory_unit("memory-1", "first fact", document_id="document\r-1")]
    _patch_memory(monkeypatch, client)

    result = runner.invoke(app, ["memory", "list"])

    assert result.exit_code == ExitCode.ERROR
    assert "provider_response_malformed" in result.stdout
    assert "document" not in result.stdout


def test_memory_delete_audit_failure_reports_backend_result_and_exits_error(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    def fail_append(*_args: Any, **_kwargs: Any) -> MemoryDeleteRecord:
        raise OSError("disk unavailable")

    client = _delete_client()
    _patch_memory(monkeypatch, client)
    monkeypatch.setattr(Session, "append_memory_delete", fail_append)

    result = runner.invoke(app, ["memory", "delete", "memory-1", "--yes"])

    assert result.exit_code == ExitCode.ERROR
    assert "已从活跃召回移除" in result.stdout
    assert "提供方保留审计副本" in result.stdout
    assert "审计写入失败" in result.stderr
    assert "已删除 1 条记忆" not in result.stdout
    assert client.delete_document_calls == []


def test_memory_purge_audit_failure_reports_backend_result_and_exits_error(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    def fail_append(*_args: Any, **_kwargs: Any) -> MemoryPurgeRecord:
        raise OSError("disk unavailable")

    client = FakeHindsightClient()
    _patch_memory(monkeypatch, client)
    monkeypatch.setattr(Session, "append_memory_purge", fail_append)

    result = runner.invoke(app, ["memory", "clear", "--yes"])

    assert result.exit_code == ExitCode.ERROR
    assert "已清空 Memory Bank" in result.stdout
    assert "审计写入失败" in result.stderr
    assert len(client.delete_bank_calls) == 1


def test_memory_delete_audit_session_failure_prevents_backend_mutation(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    client = _delete_client()
    _patch_memory(monkeypatch, client)

    def fail_create(_config: Any) -> Session:
        raise OSError("disk unavailable")

    monkeypatch.setattr(cli_module, "_create_governance_session", fail_create)
    result = runner.invoke(app, ["memory", "delete", "memory-1", "--yes"])

    assert result.exit_code == ExitCode.ERROR
    assert "审计会话创建失败" in result.stderr
    assert client.get_memory_calls == []
    assert client.delete_document_calls == []


def test_memory_search_uses_governance_list_query(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    client = FakeHindsightClient()
    client.memory_units = [
        _memory_unit("memory-1", "first fact", document_id="document-1"),
        _memory_unit("memory-2", "other fact", document_id="document-2"),
    ]
    _patch_memory(monkeypatch, client)

    result = runner.invoke(app, ["memory", "search", "fact", "--limit", "10"])

    bank = resolve_bank("auto", workdir)
    assert result.exit_code == ExitCode.OK
    assert "找到 2 条相关记忆：" in result.stdout
    assert (
        "[memory id=memory-1 source=chat time=2026-01-01T00:00:00+00:00] first fact"
        in result.stdout
    )
    assert client.list_memories_calls == [
        {"bank_id": bank, "search_query": "fact", "limit": 10, "offset": 0, "state": "valid"}
    ]


def test_memory_list_search_failures_do_not_create_audit(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    unsupported = FakeHindsightClient()
    unsupported.fail_list_memories = FakeProviderError("not implemented", status=501)
    _patch_memory(monkeypatch, unsupported)
    unsupported_result = runner.invoke(app, ["memory", "list"])
    assert unsupported_result.exit_code == ExitCode.ERROR
    assert "不支持" in unsupported_result.stdout

    unavailable = FakeHindsightClient()
    unavailable.fail_list_memories = RuntimeError("connection refused")
    _patch_memory(monkeypatch, unavailable)
    unavailable_result = runner.invoke(app, ["memory", "search", "fact"])
    assert unavailable_result.exit_code == ExitCode.ERROR
    assert "不可用" in unavailable_result.stdout

    assert SessionStore().list_sessions() == []


def test_delete_memory_invalidates_target_without_destructive_call(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    client = _delete_client()
    service = MemoryService(
        MemoryConfig(),
        workdir,
        client=client,
        warn=lambda _message: None,
    )

    result = service.delete_memory("memory-1")

    bank = resolve_bank("auto", workdir)
    assert result == MemoryDeleteResult(
        bank=bank,
        memory_id="memory-1",
        document_id="document-1",
        result="invalidated",
        memory_units_deleted=0,
        reason=None,
    )
    assert client.get_memory_calls == [{"bank_id": bank, "memory_id": "memory-1"}]
    assert client.update_memory_calls == [
        {
            "bank_id": bank,
            "memory_id": "memory-1",
            "request": MemoryInvalidationRequest(),
        }
    ]
    assert client.update_memory_calls[0]["request"].reason == MEMORY_INVALIDATION_REASON
    assert client.memories["memory-1"].state == "invalidated"
    assert client.memories["memory-sibling"].state == "valid"
    assert client.delete_document_calls == []
    assert client.delete_bank_calls == []


def test_delete_memory_is_idempotent_for_already_invalidated_target(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    client = _delete_client()
    client.memories["memory-1"].state = "invalidated"
    _patch_memory(monkeypatch, client)
    service = MemoryService(
        MemoryConfig(),
        workdir,
        client=client,
        warn=lambda _message: None,
    )

    result = service.delete_memory("memory-1")

    assert result.result == "already_invalidated"
    assert result.memory_units_deleted == 0
    assert client.update_memory_calls == []
    assert client.delete_document_calls == []
    assert client.delete_bank_calls == []


def test_delete_memory_suppresses_malformed_provider_document_id(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    client = _delete_client(document_id="document\n-1")
    _patch_memory(monkeypatch, client)
    service = MemoryService(MemoryConfig(), workdir, client=client, warn=lambda _message: None)

    result = service.delete_memory("memory-1")

    assert result.result == "invalidated"
    assert result.reason == "provider_document_id_malformed"
    assert result.document_id is None
    assert client.memories["memory-1"].state == "invalidated"
    assert client.memories["memory-sibling"].state == "valid"
    assert client.delete_document_calls == []


def test_delete_memory_classifies_missing_not_curatable_unavailable_and_malformed_outcomes(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    bank = resolve_bank("auto", workdir)

    missing = _delete_client()
    missing.fail_get_memory = FakeNotFoundError()
    missing_service = MemoryService(
        MemoryConfig(), workdir, client=missing, warn=lambda _message: None
    )
    assert missing_service.delete_memory("memory-1").result == "not_found"

    not_curatable = _delete_client()
    not_curatable.fail_update_memory = FakeProviderError("derived observation", status=422)
    not_curatable_service = MemoryService(
        MemoryConfig(), workdir, client=not_curatable, warn=lambda _message: None
    )
    not_curatable_result = not_curatable_service.delete_memory("memory-1")
    assert not_curatable_result.result == "not_curatable"
    assert not_curatable_result.reason == "memory_not_curatable"
    assert not_curatable_result.memory_units_deleted == 0

    unavailable = _delete_client()
    unavailable.fail_update_memory = RuntimeError("connection refused")
    unavailable_service = MemoryService(
        MemoryConfig(), workdir, client=unavailable, warn=lambda _message: None
    )
    unavailable_result = unavailable_service.delete_memory("memory-1")
    assert unavailable_result.result == "unavailable"
    assert unavailable_result.reason == "provider_unavailable"

    unsupported = _delete_client()
    unsupported.fail_update_memory = FakeProviderError("not implemented", status=405)
    unsupported_service = MemoryService(
        MemoryConfig(), workdir, client=unsupported, warn=lambda _message: None
    )
    unsupported_result = unsupported_service.delete_memory("memory-1")
    assert unsupported_result.result == "unsupported"
    assert unsupported_result.reason == "provider_capability_unsupported"

    malformed = _delete_client()
    malformed.update_memory_response = SimpleNamespace(
        id="memory-other",
        state="invalidated",
        document_id="document-1",
    )
    malformed_service = MemoryService(
        MemoryConfig(), workdir, client=malformed, warn=lambda _message: None
    )
    malformed_result = malformed_service.delete_memory("memory-1")
    assert malformed_result.result == "failed"
    assert malformed_result.reason == "provider_response_malformed"
    assert malformed_result.memory_units_deleted == 0
    assert bank == resolve_bank("auto", workdir)


def test_delete_memory_rejects_malformed_target_before_update(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    mismatched = _delete_client()
    mismatched.memories["memory-1"].id = "memory-other"
    mismatched_service = MemoryService(
        MemoryConfig(), workdir, client=mismatched, warn=lambda _message: None
    )
    mismatched_result = mismatched_service.delete_memory("memory-1")
    assert mismatched_result.result == "unavailable"
    assert mismatched_result.reason == "provider_response_malformed"
    assert mismatched.update_memory_calls == []

    unknown_state = _delete_client()
    unknown_state.memories["memory-1"].state = "curating"
    unknown_state_service = MemoryService(
        MemoryConfig(), workdir, client=unknown_state, warn=lambda _message: None
    )
    unknown_state_result = unknown_state_service.delete_memory("memory-1")
    assert unknown_state_result.result == "unavailable"
    assert unknown_state_result.reason == "provider_response_malformed"
    assert unknown_state.update_memory_calls == []


def test_memory_list_and_search_exclude_invalidated_entries_by_default(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    client = FakeHindsightClient()
    client.memory_units = [
        _memory_unit("memory-valid", "valid fact", document_id="document-1"),
        _memory_unit(
            "memory-invalid",
            "invalidated fact",
            document_id="document-2",
            state="invalidated",
        ),
    ]
    _patch_memory(monkeypatch, client)
    service = MemoryService(MemoryConfig(), workdir, client=client, warn=lambda _message: None)

    listed = service.list_memories(search_query="", limit=10, offset=0)
    searched = service.list_memories(search_query="fact", limit=10, offset=0)

    assert [entry.id for entry in listed.entries] == ["memory-valid"]
    assert listed.total == 1
    assert [entry.id for entry in searched.entries] == ["memory-valid"]
    assert searched.total == 1
    assert client.list_memories_calls == [
        {
            "bank_id": service.bank_id,
            "search_query": None,
            "limit": 10,
            "offset": 0,
            "state": "valid",
        },
        {
            "bank_id": service.bank_id,
            "search_query": "fact",
            "limit": 10,
            "offset": 0,
            "state": "valid",
        },
    ]


def test_memory_list_rejects_nonvalid_provider_filter_response(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    client = FakeHindsightClient()
    client.memory_units = [
        _memory_unit("memory-1", "secret", document_id="document-1", state="invalidated")
    ]
    client.list_memories_response = SimpleNamespace(
        items=client.memory_units,
        total=1,
        limit=10,
        offset=0,
    )
    _patch_memory(monkeypatch, client)

    result = runner.invoke(app, ["memory", "list"])

    assert result.exit_code == ExitCode.ERROR
    assert "provider_response_malformed" in result.stdout


def test_memory_list_rejects_pagination_bound_violation(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    client = FakeHindsightClient()
    client.memory_units = [
        _memory_unit("memory-1", "first", document_id="document-1"),
        _memory_unit("memory-2", "second", document_id="document-2"),
    ]
    client.list_memories_response = SimpleNamespace(
        items=client.memory_units,
        total=1,
        limit=1,
        offset=0,
    )
    _patch_memory(monkeypatch, client)

    result = runner.invoke(app, ["memory", "list", "--limit", "1"])

    assert result.exit_code == ExitCode.ERROR
    assert "provider_response_malformed" in result.stdout


def test_memory_delete_success_reports_recall_removal_and_provider_audit_copy(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    client = _delete_client()
    _patch_memory(monkeypatch, client)

    result = runner.invoke(app, ["memory", "delete", "memory-1", "--yes"])

    assert result.exit_code == ExitCode.OK
    assert "已从活跃召回移除 1 条记忆：memory-1。" in result.stdout
    assert "提供方保留审计副本" in result.stdout
    assert "已删除" not in result.stdout
    assert client.update_memory_calls != []
    assert client.delete_document_calls == []
    assert client.delete_bank_calls == []

    metas = SessionStore().list_sessions()
    assert len(metas) == 1
    audit = SessionStore().load(metas[0].id)
    assert len(audit.records) == 1
    delete_record = audit.records[0]
    assert isinstance(delete_record, MemoryDeleteRecord)
    assert delete_record.result == "invalidated"
    assert delete_record.memory_units_deleted == 0


def test_memory_delete_failure_states_audit_without_physical_success(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    not_found = _delete_client()
    not_found.fail_get_memory = FakeNotFoundError()
    _patch_memory(monkeypatch, not_found)
    not_found_result = runner.invoke(app, ["memory", "delete", "memory-1", "--yes"])
    assert not_found_result.exit_code == ExitCode.ERROR
    assert "未找到要删除的记忆" in not_found_result.stdout
    assert not_found.delete_document_calls == []

    not_curatable = _delete_client()
    not_curatable.fail_update_memory = FakeProviderError("derived observation", status=422)
    _patch_memory(monkeypatch, not_curatable)
    not_curatable_result = runner.invoke(app, ["memory", "delete", "memory-1", "--yes"])
    assert not_curatable_result.exit_code == ExitCode.ERROR
    assert "记忆不可整理" in not_curatable_result.stdout
    assert "memory_not_curatable" in not_curatable_result.stdout

    unsupported = _delete_client()
    unsupported.fail_update_memory = FakeProviderError("not implemented", status=405)
    _patch_memory(monkeypatch, unsupported)
    unsupported_result = runner.invoke(app, ["memory", "delete", "memory-1", "--yes"])
    assert unsupported_result.exit_code == ExitCode.ERROR
    assert "删除不支持" in unsupported_result.stdout

    unavailable = _delete_client()
    unavailable.fail_update_memory = RuntimeError("connection refused")
    _patch_memory(monkeypatch, unavailable)
    unavailable_result = runner.invoke(app, ["memory", "delete", "memory-1", "--yes"])
    assert unavailable_result.exit_code == ExitCode.ERROR
    assert "删除不可用" in unavailable_result.stdout

    failed = _delete_client()
    failed.update_memory_response = SimpleNamespace(
        id="memory-other",
        state="invalidated",
        document_id="document-1",
    )
    _patch_memory(monkeypatch, failed)
    failed_result = runner.invoke(app, ["memory", "delete", "memory-1", "--yes"])
    assert failed_result.exit_code == ExitCode.ERROR
    assert "删除结果不一致" in failed_result.stdout

    metas = SessionStore().list_sessions()
    assert len(metas) == 5
    audited_results: set[str] = set()
    for meta in metas:
        audit = SessionStore().load(meta.id)
        assert len(audit.records) == 1
        record = audit.records[0]
        assert isinstance(record, MemoryDeleteRecord)
        assert record.memory_units_deleted == 0
        audited_results.add(record.result)
    assert audited_results == {"not_found", "not_curatable", "unsupported", "unavailable", "failed"}


def test_memory_delete_confirmation_gates_logical_invalidation(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    noninteractive_client = _delete_client()
    _patch_memory(monkeypatch, noninteractive_client)
    missing_confirmation = runner.invoke(app, ["memory", "delete", "memory-1"])
    assert missing_confirmation.exit_code == ExitCode.USAGE
    assert noninteractive_client.get_memory_calls == []
    assert noninteractive_client.get_document_calls == []
    assert noninteractive_client.update_memory_calls == []
    assert noninteractive_client.delete_document_calls == []
    assert noninteractive_client.delete_bank_calls == []
    assert SessionStore().list_sessions() == []

    declined_client = _delete_client()
    _patch_memory(monkeypatch, declined_client)
    monkeypatch.setattr(cli_module, "_confirm_memory_mutation", lambda **_kwargs: False)
    declined = runner.invoke(app, ["memory", "delete", "memory-1"])
    assert declined.exit_code == ExitCode.OK
    assert "已取消。" in declined.stdout
    assert declined_client.get_memory_calls == []
    assert declined_client.update_memory_calls == []
    assert declined_client.delete_document_calls == []
    assert declined_client.delete_bank_calls == []
    assert SessionStore().list_sessions() == []

    confirmed_client = _delete_client()
    _patch_memory(monkeypatch, confirmed_client)
    monkeypatch.setattr(cli_module, "_confirm_memory_mutation", lambda **_kwargs: True)
    confirmed = runner.invoke(app, ["memory", "delete", "memory-1", "--yes"])
    assert confirmed.exit_code == ExitCode.OK
    assert "已从活跃召回移除" in confirmed.stdout
    assert "已删除" not in confirmed.stdout
    assert confirmed_client.get_memory_calls != []
    assert len(confirmed_client.update_memory_calls) == 1
    assert confirmed_client.delete_document_calls == []
    assert confirmed_client.delete_bank_calls == []


def test_delete_memory_rejects_unsafe_id_without_backend_call(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    client = _delete_client()
    _patch_memory(monkeypatch, client)
    service = MemoryService(
        MemoryConfig(),
        workdir,
        client=client,
        warn=lambda _message: None,
    )
    unsafe_ids = ["", "   ", "memory\n-1", "memory\x7f-1", "m" * 257]

    for memory_id in unsafe_ids:
        with pytest.raises(MemoryGovernanceValidationError):
            service.delete_memory(memory_id)

    cli_result = runner.invoke(app, ["memory", "delete", "memory\n-1", "--yes"])

    assert cli_result.exit_code == ExitCode.USAGE
    assert client.get_memory_calls == []
    assert client.get_document_calls == []
    assert client.delete_document_calls == []
    assert client.update_memory_calls == []


def test_purge_bank_rejects_unsuccessful_or_impossible_response(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    unsuccessful = FakeHindsightClient()
    unsuccessful.delete_bank_response = SimpleNamespace(success=False, deleted_count=0)
    _patch_memory(monkeypatch, unsuccessful)
    unsuccessful_service = MemoryService(
        MemoryConfig(),
        workdir,
        client=unsuccessful,
        warn=lambda _message: None,
    )
    unsuccessful_result = unsuccessful_service.purge_bank()

    assert unsuccessful_result.result == "unavailable"
    assert unsuccessful_result.reason == "provider_delete_unsuccessful"

    malformed = FakeHindsightClient()
    malformed.delete_bank_response = SimpleNamespace(success=True, deleted_count=-1)
    malformed_service = MemoryService(
        MemoryConfig(),
        workdir,
        client=malformed,
        warn=lambda _message: None,
    )
    malformed_result = malformed_service.purge_bank()

    assert malformed_result.result == "unavailable"
    assert malformed_result.reason == "provider_response_malformed"


def test_memory_clear_requires_confirmation_and_calls_delete_bank_once(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    noninteractive_client = FakeHindsightClient()
    _patch_memory(monkeypatch, noninteractive_client)
    missing_confirmation = runner.invoke(app, ["memory", "clear"])
    assert missing_confirmation.exit_code == ExitCode.USAGE
    assert noninteractive_client.delete_bank_calls == []
    assert SessionStore().list_sessions() == []

    declined_client = FakeHindsightClient()
    _patch_memory(monkeypatch, declined_client)
    monkeypatch.setattr(cli_module, "_confirm_memory_mutation", lambda **_kwargs: False)
    declined = runner.invoke(app, ["memory", "clear"])
    assert declined.exit_code == ExitCode.OK
    assert "已取消。" in declined.stdout
    assert declined_client.delete_bank_calls == []
    assert SessionStore().list_sessions() == []

    confirmed_client = FakeHindsightClient()
    _patch_memory(monkeypatch, confirmed_client)
    monkeypatch.setattr(cli_module, "_confirm_memory_mutation", lambda **_kwargs: True)
    confirmed = runner.invoke(app, ["memory", "clear", "--yes"])
    assert confirmed.exit_code == ExitCode.OK
    assert "已清空" in confirmed.stdout
    bank = resolve_bank("auto", workdir)
    assert confirmed_client.delete_bank_calls == [{"bank_id": bank}]
    metas = SessionStore().list_sessions()
    assert len(metas) == 1
    assert metas[0].model == "memory-governance"
    loaded = SessionStore().load(metas[0].id)
    assert len(loaded.records) == 1
    assert loaded.records[0].__dict__["result"] == "purged"


def test_delete_and_purge_audits_are_distinct_round_trips(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    delete_client = _delete_client()
    _patch_memory(monkeypatch, delete_client)
    delete_result = runner.invoke(app, ["memory", "delete", "memory-1", "--yes"])
    assert delete_result.exit_code == ExitCode.OK
    assert "提供方保留审计副本" in delete_result.stdout
    assert delete_client.delete_document_calls == []

    purge_client = FakeHindsightClient()
    _patch_memory(monkeypatch, purge_client)
    purge_result = runner.invoke(app, ["memory", "clear", "--yes"])
    assert purge_result.exit_code == ExitCode.OK

    metas = SessionStore().list_sessions()
    assert len(metas) == 2
    assert all(meta.model == "memory-governance" for meta in metas)
    audits = [SessionStore().load(meta.id) for meta in metas]
    audit_types = {type(record).__name__ for audit in audits for record in audit.records}
    assert audit_types == {"MemoryDeleteRecord", "MemoryPurgeRecord"}
    assert any(
        isinstance(record, MemoryDeleteRecord) for audit in audits for record in audit.records
    )
    assert any(
        isinstance(record, MemoryPurgeRecord) for audit in audits for record in audit.records
    )
    assert all(len(audit.records) == 1 for audit in audits)
    delete_audits = [
        record
        for audit in audits
        for record in audit.records
        if isinstance(record, MemoryDeleteRecord)
    ]
    assert all(record.result == "invalidated" for record in delete_audits)
    assert all(record.memory_units_deleted == 0 for record in delete_audits)
    for audit in audits:
        reloaded = SessionStore().load(audit.meta.id)
        assert reloaded.records == audit.records


def test_unsupported_delete_and_purge_audits_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    delete_client = _delete_client()
    delete_client.fail_get_memory = FakeProviderError("not implemented", status=405)
    _patch_memory(monkeypatch, delete_client)
    delete_result = runner.invoke(app, ["memory", "delete", "memory-1", "--yes"])
    assert delete_result.exit_code == ExitCode.ERROR
    assert delete_client.delete_document_calls == []

    purge_client = FakeHindsightClient()
    purge_client.fail_delete_bank = FakeProviderError("not implemented", status=501)
    _patch_memory(monkeypatch, purge_client)
    purge_result = runner.invoke(app, ["memory", "clear", "--yes"])
    assert purge_result.exit_code == ExitCode.ERROR
    assert len(purge_client.delete_bank_calls) == 1

    metas = SessionStore().list_sessions()
    assert len(metas) == 2
    loaded_audits = [SessionStore().load(meta.id) for meta in metas]
    results = [record.__dict__["result"] for audit in loaded_audits for record in audit.records]
    assert set(results) == {"unsupported"}
    assert "purged" not in set(results)
    assert "deleted" not in set(results)
