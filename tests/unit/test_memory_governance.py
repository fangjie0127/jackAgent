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
from jackagent.core.session import SessionStore
from tests.unit.fakes import FakeHindsightClient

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
    unsupported.fail_list_memories = RuntimeError("not implemented")
    unsupported.fail_list_memories.status = 501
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
