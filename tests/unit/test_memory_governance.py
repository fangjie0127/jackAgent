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
from jackagent.core.memory_governance import MemoryDeleteResult, MemoryGovernanceValidationError
from jackagent.core.session import SessionStore
from tests.unit.fakes import FakeHindsightClient, FakeProviderError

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


def _memory_unit(memory_id: str, text: str, *, document_id: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        id=memory_id,
        text=text,
        tags=["source:chat"],
        mentioned_at="2026-01-01T00:00:00+00:00",
        document_id=document_id,
    )


def _delete_client(
    *,
    memory_id: str = "memory-1",
    document_id: str = "document-1",
    memory_unit_count: int = 1,
) -> FakeHindsightClient:
    client = FakeHindsightClient()
    client.memories = {memory_id: _memory_unit(memory_id, "first fact", document_id=document_id)}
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
        {"bank_id": bank, "search_query": None, "limit": 1, "offset": 1}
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
        {"bank_id": bank, "search_query": "fact", "limit": 10, "offset": 0}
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


def test_delete_memory_deletes_single_unit_document(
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

    result = service.delete_memory("memory-1")

    bank = resolve_bank("auto", workdir)
    assert result == MemoryDeleteResult(
        bank=bank,
        memory_id="memory-1",
        document_id="document-1",
        result="deleted",
        memory_units_deleted=1,
        reason=None,
    )
    assert client.get_memory_calls == [{"bank_id": bank, "memory_id": "memory-1"}]
    assert client.get_document_calls == [{"bank_id": bank, "document_id": "document-1"}]
    assert client.delete_document_calls == [{"bank_id": bank, "document_id": "document-1"}]


def test_delete_memory_refuses_multi_unit_document_without_delete_call(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    client = _delete_client(memory_unit_count=3)
    client.delete_document_response = SimpleNamespace(
        success=True,
        document_id="document-1",
        memory_units_deleted=3,
    )
    _patch_memory(monkeypatch, client)
    service = MemoryService(
        MemoryConfig(),
        workdir,
        client=client,
        warn=lambda _message: None,
    )

    result = service.delete_memory("memory-1")

    assert result.result == "unsupported"
    assert result.reason == "document_contains_multiple_units"
    assert client.get_memory_calls != []
    assert client.get_document_calls != []
    assert client.delete_document_calls == []


def test_delete_memory_reports_unsupported_without_success(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    client = _delete_client()
    client.fail_get_memory = FakeProviderError("not implemented", status=405)
    _patch_memory(monkeypatch, client)

    result = runner.invoke(app, ["memory", "delete", "memory-1", "--yes"])

    assert result.exit_code == ExitCode.ERROR
    assert "不支持" in result.stdout
    assert "已删除" not in result.stdout
    assert "success" not in result.stdout.lower()
    assert client.delete_document_calls == []


def test_memory_delete_confirmation_gates_backend_call(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
) -> None:
    noninteractive_client = _delete_client()
    _patch_memory(monkeypatch, noninteractive_client)
    missing_confirmation = runner.invoke(app, ["memory", "delete", "memory-1"])
    assert missing_confirmation.exit_code == ExitCode.USAGE
    assert noninteractive_client.get_memory_calls == []
    assert noninteractive_client.get_document_calls == []
    assert noninteractive_client.delete_document_calls == []

    declined_client = _delete_client()
    _patch_memory(monkeypatch, declined_client)
    monkeypatch.setattr(cli_module, "_confirm_memory_mutation", lambda **_kwargs: False)
    declined = runner.invoke(app, ["memory", "delete", "memory-1"])
    assert declined.exit_code == ExitCode.OK
    assert "已取消。" in declined.stdout
    assert declined_client.get_memory_calls == []
    assert declined_client.delete_document_calls == []

    confirmed_client = _delete_client()
    _patch_memory(monkeypatch, confirmed_client)
    monkeypatch.setattr(cli_module, "_confirm_memory_mutation", lambda **_kwargs: True)
    confirmed = runner.invoke(app, ["memory", "delete", "memory-1", "--yes"])
    assert confirmed.exit_code == ExitCode.OK
    assert "已删除" in confirmed.stdout
    assert confirmed_client.get_memory_calls != []
    assert confirmed_client.get_document_calls != []
    assert len(confirmed_client.delete_document_calls) == 1


def test_memory_delete_rejects_unsafe_id_without_backend_call(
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
