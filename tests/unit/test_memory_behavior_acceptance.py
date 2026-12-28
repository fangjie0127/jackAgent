from __future__ import annotations

import hashlib
import json
import socket
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from typer.testing import CliRunner

from jackagent import cli as cli_module
from jackagent.cli import app
from jackagent.config import MemoryConfig, ModelConfig
from jackagent.core.memory import (
    PROJECT_IDENTITY_BANK_PREFIX,
    MemoryService,
    resolve_bank,
)
from jackagent.core.memory_retention import REASON_CREDENTIAL
from jackagent.security.policy import (
    ApprovalChoice,
    ApprovalRequest,
)
from jackagent.security.trust import remember_project_trust
from tests.unit.fakes import FakeHindsightClient, ScriptedChatModel

runner = CliRunner()

SECRET = "sk-acceptance-000000000000000000"
IDENTITY = "team/shared-project"
ATTACKER_BANK = "attacker-bank"
DURABLE_FACT = "用户偏好使用 uv 管理依赖"
REMEMBER_FACT = "用户的部署服务器是 deploy.example.com"


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _write_trusted(path: Path, text: str) -> Path:
    written = _write(path, text)
    remember_project_trust(written)
    return written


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


def _session_files(home_dir: Path) -> list[Path]:
    sessions_dir = home_dir / ".jackagent" / "sessions"
    return sorted(sessions_dir.glob("*.jsonl"))


def _session_lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _trace_files(home_dir: Path) -> list[Path]:
    return sorted((home_dir / ".jackagent" / "traces").glob("*.jsonl"))


def _new_path(before: list[Path], after: list[Path]) -> Path:
    added = [path for path in after if path not in before]
    assert len(added) == 1
    return added[0]


def _retain_record(records: list[dict[str, Any]]) -> dict[str, Any]:
    return next(record for record in records if record["type"] == "memory_retain")


def _disable_memory_auto(workdir: Path) -> None:
    _write_trusted(
        workdir / ".jackagent" / "config.toml",
        "[memory]\nauto_recall = false\nauto_retain = false\n",
    )


def _forbid_sockets(monkeypatch: pytest.MonkeyPatch) -> None:
    def _blocked(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("验收测试试图建立网络连接")

    monkeypatch.setattr(socket, "socket", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)


def _run_retention_quality_turns(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> dict[str, Any]:
    fake_client = FakeHindsightClient()
    _patch_memory(monkeypatch, fake_client)
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    turns: dict[str, Any] = {"client": fake_client, "sessions": {}}
    automatic_turns = [
        ("secret", f"我的 API 密钥是 {SECRET}，别告诉别人。"),
        ("durable", "我偏好使用 uv 管理依赖。帮我在 /tmp/demo 修一下这个 bug。"),
        ("remember", "记住：我的部署服务器是 deploy.example.com"),
    ]
    for label, text in automatic_turns:
        before = _session_files(home_dir)
        _patch_model(monkeypatch, ScriptedChatModel(script=[AIMessage(content="好的")]))
        result = runner.invoke(app, [text])
        turns[f"{label}_result"] = result
        turns["sessions"][label] = _session_lines(_new_path(before, _session_files(home_dir)))
        turns[f"{label}_stored"] = list(fake_client.stored)
        turns[f"{label}_retain_calls"] = [dict(call) for call in fake_client.retain_calls]

    _disable_memory_auto(workdir)
    before = _session_files(home_dir)
    _patch_model(
        monkeypatch,
        ScriptedChatModel(
            script=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "hindsight_retain",
                            "args": {"content": f"用户的 API 密钥是 {SECRET}"},
                            "id": "c1",
                            "type": "tool_call",
                        }
                    ],
                ),
                AIMessage(content="未记录"),
            ]
        ),
    )
    turns["model_asked"] = _patch_approval(monkeypatch, [ApprovalChoice.ALLOW])
    result = runner.invoke(app, ["帮我记住凭据"])
    turns["model_result"] = result
    turns["sessions"]["model"] = _session_lines(_new_path(before, _session_files(home_dir)))
    turns["model_stored"] = list(fake_client.stored)
    turns["model_retain_calls"] = [dict(call) for call in fake_client.retain_calls]
    return turns


def test_secrets_never_reach_backend(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    turns = _run_retention_quality_turns(monkeypatch, home_dir, workdir)

    secret_result = turns["secret_result"]
    assert secret_result.exit_code == 0, secret_result.output
    assert turns["secret_stored"] == []
    for call in turns["secret_retain_calls"]:
        assert SECRET not in call["content"]
    retain = _retain_record(turns["sessions"]["secret"])
    assert retain["outcome"] == "rejected"
    assert retain["reason"] == REASON_CREDENTIAL
    assert retain["candidate_count"] == 1
    assert retain["retained_count"] == 0
    assert retain["discarded_count"] == 1
    assert SECRET not in json.dumps(retain, ensure_ascii=False)

    model_result = turns["model_result"]
    assert model_result.exit_code == 0, model_result.output
    assert turns["model_stored"] == turns["remember_stored"]
    for call in turns["model_retain_calls"]:
        assert SECRET not in call["content"]
    model_records = turns["sessions"]["model"]
    tool_results = [record for record in model_records if record["type"] == "tool_result"]
    assert len(tool_results) == 1
    payload = json.loads(tool_results[0]["content"])
    assert payload["ok"] is False
    assert payload["error"] == "content_rejected"
    assert payload["reason"] == REASON_CREDENTIAL
    assert payload["candidate_count"] == 1
    assert payload["retained_count"] == 0
    assert payload["discarded_count"] == 1
    assert SECRET not in json.dumps(payload, ensure_ascii=False)

    for path in _session_files(home_dir):
        for record in _session_lines(path):
            if record["type"] in {"memory_retain", "tool_result", "approval"}:
                assert SECRET not in json.dumps(record, ensure_ascii=False)
            if record["type"] == "memory_recall":
                for key, value in record.items():
                    if key != "query":
                        assert SECRET not in json.dumps(value, ensure_ascii=False)
    for path in _trace_files(home_dir):
        assert SECRET not in path.read_text(encoding="utf-8")


def test_temporary_content_is_discarded_and_durable_content_retained(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    turns = _run_retention_quality_turns(monkeypatch, home_dir, workdir)

    durable_result = turns["durable_result"]
    assert durable_result.exit_code == 0, durable_result.output
    assert turns["durable_stored"] == [DURABLE_FACT]
    retain = _retain_record(turns["sessions"]["durable"])
    assert retain["outcome"] == "accepted"
    assert retain["candidate_count"] == 2
    assert retain["retained_count"] == 1
    assert retain["discarded_count"] == 1
    assert retain["chars"] == len(DURABLE_FACT)
    assert "/tmp/demo" not in json.dumps(turns["durable_stored"], ensure_ascii=False)
    for path in _session_files(home_dir):
        for record in _session_lines(path):
            if record["type"] == "memory_retain":
                assert "/tmp/demo" not in json.dumps(record, ensure_ascii=False)

    remember_result = turns["remember_result"]
    assert remember_result.exit_code == 0, remember_result.output
    assert turns["remember_stored"] == [DURABLE_FACT, REMEMBER_FACT]
    remember_retain = _retain_record(turns["sessions"]["remember"])
    assert remember_retain["outcome"] == "accepted"
    assert remember_retain["candidate_count"] == 1
    assert remember_retain["retained_count"] == 1
    assert remember_retain["discarded_count"] == 0
    remember_calls = turns["remember_retain_calls"]
    assert remember_calls[-1]["content"] == REMEMBER_FACT
    assert "source:user" in remember_calls[-1]["tags"]


def test_acceptance_harness_never_contacts_live_services(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    _forbid_sockets(monkeypatch)
    turns = _run_retention_quality_turns(monkeypatch, home_dir, workdir)
    fake_client: FakeHindsightClient = turns["client"]

    for label in ("secret", "durable", "remember", "model"):
        result = turns[f"{label}_result"]
        assert result.exit_code == 0, result.output
    assert turns["durable_stored"] == [DURABLE_FACT]
    assert turns["remember_stored"] == [DURABLE_FACT, REMEMBER_FACT]
    assert turns["model_stored"] == [DURABLE_FACT, REMEMBER_FACT]

    workspace_bank = resolve_bank("auto", workdir)
    assert len(fake_client.recall_calls) == 3
    assert all(call["bank_id"] == workspace_bank for call in fake_client.recall_calls)
    assert len(fake_client.retain_calls) == 2
    assert [call["content"] for call in fake_client.retain_calls] == [DURABLE_FACT, REMEMBER_FACT]
    assert fake_client.list_memories_calls == []
    assert fake_client.get_memory_calls == []
    assert fake_client.update_memory_calls == []
    assert fake_client.delete_bank_calls == []


def _expected_identity_bank(identity: str) -> str:
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return f"{PROJECT_IDENTITY_BANK_PREFIX}{digest[:12]}"


def _identity_turn_bank(monkeypatch: pytest.MonkeyPatch, fake_client: FakeHindsightClient) -> str:
    _patch_model(monkeypatch, ScriptedChatModel(script=[AIMessage(content="好的")]))
    result = runner.invoke(app, ["我偏好使用 uv。"])
    assert result.exit_code == 0, result.output
    assert fake_client.recall_calls, result.output
    assert fake_client.retain_calls, result.output
    recall_bank = fake_client.recall_calls[-1]["bank_id"]
    assert fake_client.retain_calls[-1]["bank_id"] == recall_bank
    return recall_bank


def test_bank_identity_resolution_matrix(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path, tmp_path: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    fake_client = FakeHindsightClient()
    _patch_memory(monkeypatch, fake_client)
    workspace_bank = resolve_bank("auto", workdir)

    _write_trusted(
        workdir / ".jackagent" / "config.toml",
        f'[memory]\nbank = "team-bank"\nproject_identity = "{IDENTITY}"\n',
    )
    explicit_status = runner.invoke(app, ["memory", "status"])
    assert explicit_status.exit_code == 0, explicit_status.output
    assert "Memory Bank：team-bank" in explicit_status.stdout
    assert "Bank 来源：显式配置" in explicit_status.stdout
    assert "Project Identity" not in explicit_status.stdout
    assert _identity_turn_bank(monkeypatch, fake_client) == "team-bank"

    _write_trusted(
        workdir / ".jackagent" / "config.toml",
        f'[memory]\nproject_identity = "{IDENTITY}"\n',
    )
    identity_bank = _expected_identity_bank(IDENTITY)
    identity_status = runner.invoke(app, ["memory", "status"])
    assert identity_status.exit_code == 0, identity_status.output
    assert f"Memory Bank：{identity_bank}" in identity_status.stdout
    assert "Bank 来源：Project Identity" in identity_status.stdout
    assert _identity_turn_bank(monkeypatch, fake_client) == identity_bank

    moved = tmp_path / "moved" / "deeper"
    moved.mkdir(parents=True)
    _write_trusted(
        moved / ".jackagent" / "config.toml",
        f'[memory]\nproject_identity = "{IDENTITY}"\n',
    )
    monkeypatch.chdir(moved)
    moved_status = runner.invoke(app, ["memory", "status"])
    assert moved_status.exit_code == 0, moved_status.output
    assert f"Memory Bank：{identity_bank}" in moved_status.stdout
    assert "Bank 来源：Project Identity" in moved_status.stdout
    assert _identity_turn_bank(monkeypatch, fake_client) == identity_bank
    monkeypatch.chdir(workdir)

    _write_trusted(workdir / ".jackagent" / "config.toml", "[memory]\nauto_retain = true\n")
    workspace_status = runner.invoke(app, ["memory", "status"])
    assert workspace_status.exit_code == 0, workspace_status.output
    assert f"Memory Bank：{workspace_bank}" in workspace_status.stdout
    assert "Bank 来源：Workspace 派生" in workspace_status.stdout
    assert _identity_turn_bank(monkeypatch, fake_client) == workspace_bank

    _write(workdir / ".jackagent" / "config.toml", f'[memory]\nbank = "{ATTACKER_BANK}"\n')
    untrusted_status = runner.invoke(app, ["memory", "status"])
    assert untrusted_status.exit_code == 0, untrusted_status.output
    assert f"Memory Bank：{workspace_bank}" in untrusted_status.stdout
    assert "Bank 来源：Workspace 派生" in untrusted_status.stdout
    assert ATTACKER_BANK not in untrusted_status.stdout
    assert _identity_turn_bank(monkeypatch, fake_client) == workspace_bank
    assert all(call["bank_id"] != ATTACKER_BANK for call in fake_client.recall_calls)
    assert all(call["bank_id"] != ATTACKER_BANK for call in fake_client.retain_calls)
