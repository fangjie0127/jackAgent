from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from typer.testing import CliRunner

from jackagent import cli as cli_module
from jackagent.cli import app
from jackagent.config import MemoryConfig, ModelConfig
from jackagent.core.memory import MemoryService
from jackagent.security.policy import ApprovalChoice, ApprovalRequest
from jackagent.security.trust import remember_project_trust
from tests.unit.fakes import FakeHindsightClient, ScriptedChatModel

runner = CliRunner()


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _write_trusted(path: Path, text: str) -> Path:
    written = _write(path, text)
    remember_project_trust(written)
    return written


def _retain_call(call_id: str, content: str = "用户偏好 uv") -> AIMessage:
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


def _write_call(call_id: str, content: str = "用户偏好 uv") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "write_file",
                "args": {"file_path": "notes.md", "content": content},
                "id": call_id,
                "type": "tool_call",
            }
        ],
    )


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


def _disable_memory_auto(workdir: Path) -> None:
    _write_trusted(
        workdir / ".jackagent" / "config.toml",
        "[memory]\nauto_recall = false\nauto_retain = false\n",
    )


def _line_for(stdout: str, needle: str) -> str:
    return next(line for line in stdout.splitlines() if needle in line)


def test_tools_command_lists_groups_tools_risk_and_enabled_state(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    _patch_memory(monkeypatch, FakeHindsightClient())
    result = runner.invoke(app, ["tools"])
    assert result.exit_code == 0
    assert "分组" in result.stdout
    assert "工具" in result.stdout
    assert "风险等级" in result.stdout
    assert "启用状态" in result.stdout
    for name in (
        "ls",
        "read_file",
        "write_file",
        "edit_file",
        "delete",
        "glob",
        "grep",
        "run_shell",
        "ask_user",
        "hindsight_recall",
        "hindsight_reflect",
        "hindsight_retain",
    ):
        assert name in result.stdout
    retain_line = _line_for(result.stdout, "hindsight_retain")
    assert "memory" in retain_line
    assert "write" in retain_line
    assert "启用" in retain_line
    assert "未启用" not in retain_line
    for name in ("write_file", "edit_file", "delete"):
        line = _line_for(result.stdout, name)
        assert "fs" in line
        assert "write" in line
        assert "启用" in line
        assert "未启用" not in line
    shell_line = _line_for(result.stdout, "run_shell")
    assert "shell" in shell_line
    assert "exec" in shell_line
    assert "启用" in shell_line
    assert "未启用" not in shell_line
    task_line = _line_for(result.stdout, "task")
    assert "subagent" in task_line
    assert "exec" in task_line
    assert "启用" in task_line
    assert "未启用" not in task_line


def test_tools_command_reflects_disabled_memory_group(workdir: Path) -> None:
    _write_trusted(workdir / ".jackagent" / "config.toml", "[memory]\nenabled = false\n")
    result = runner.invoke(app, ["tools"])
    assert result.exit_code == 0
    for name in ("hindsight_recall", "hindsight_reflect", "hindsight_retain"):
        assert "未启用" in _line_for(result.stdout, name)
    assert "启用" in _line_for(result.stdout, "read_file")
    assert "未启用" not in _line_for(result.stdout, "read_file")


def test_tools_command_reflects_readonly_policy(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    _patch_memory(monkeypatch, FakeHindsightClient())
    _write_trusted(workdir / ".jackagent" / "config.toml", '[agent]\napproval = "readonly"\n')
    result = runner.invoke(app, ["tools"])
    assert result.exit_code == 0
    retain_line = _line_for(result.stdout, "hindsight_retain")
    assert "未启用" in retain_line
    recall_line = _line_for(result.stdout, "hindsight_recall")
    assert "未启用" not in recall_line
    for name in ("write_file", "edit_file", "delete", "run_shell"):
        assert "未启用" in _line_for(result.stdout, name)
    read_line = _line_for(result.stdout, "read_file")
    assert "未启用" not in read_line


def test_tools_command_marks_memory_disabled_when_hindsight_unreachable(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    fake_client = FakeHindsightClient()
    fake_client.fail_version = RuntimeError("connection refused")
    _patch_memory(monkeypatch, fake_client)
    result = runner.invoke(app, ["tools"])
    assert result.exit_code == 0
    for name in ("hindsight_recall", "hindsight_reflect", "hindsight_retain"):
        assert "未启用" in _line_for(result.stdout, name)
    assert "警告：长期记忆不可用" in result.stderr
    assert "connection refused" in result.stderr


def test_cli_ask_non_tty_with_write_call_fails_with_alternatives(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    _disable_memory_auto(workdir)
    fake_client = FakeHindsightClient()
    _patch_memory(monkeypatch, fake_client)
    fake = ScriptedChatModel(script=[_retain_call("c1"), AIMessage(content="不应出现")])
    _patch_model(monkeypatch, fake)

    result = runner.invoke(app, ["记住我偏好 uv"])

    assert result.exit_code == 1
    assert "非交互模式" in result.stderr
    assert "--approval readonly" in result.stderr
    assert "--approval auto" in result.stderr
    assert fake_client.stored == []
    assert fake.script_index == 1
    files = _session_files(home_dir)
    assert len(files) == 1
    records = _session_lines(files[0])
    assert [record["type"] for record in records] == [
        "session_meta",
        "user_message",
        "tool_call",
        "tool_result",
    ]
    assert records[2]["risk"] == "write"
    assert records[3]["ok"] is False


def test_cli_auto_non_tty_with_outside_delete_fails_with_path_not_flags(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    _disable_memory_auto(workdir)
    _patch_memory(monkeypatch, FakeHindsightClient())
    outside = workdir.parent / "outside"
    outside.mkdir()
    victim = outside / "victim.txt"
    victim.write_text("keep", encoding="utf-8")
    fake = ScriptedChatModel(
        script=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "run_shell",
                        "args": {"command": f"rm -rf {outside}/victim.txt"},
                        "id": "c1",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content="不应出现"),
        ]
    )
    _patch_model(monkeypatch, fake)

    result = runner.invoke(app, ["--approval", "auto", "删除外部文件"])

    assert result.exit_code == 1
    assert "非交互模式" in result.stderr
    assert "工作区之外的路径" in result.stderr
    assert str(victim.resolve()) in result.stderr
    assert "请改用 --approval" not in result.stderr
    assert victim.read_text(encoding="utf-8") == "keep"
    records = _session_lines(_session_files(home_dir)[0])
    assert [record["type"] for record in records] == [
        "session_meta",
        "user_message",
        "tool_call",
        "tool_result",
    ]
    assert records[3]["ok"] is False


def test_cli_json_ask_non_tty_emits_approval_unavailable_error(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    _disable_memory_auto(workdir)
    fake_client = FakeHindsightClient()
    _patch_memory(monkeypatch, fake_client)
    fake = ScriptedChatModel(script=[_retain_call("c1"), AIMessage(content="不应出现")])
    _patch_model(monkeypatch, fake)

    result = runner.invoke(app, ["记住我偏好 uv", "--output-format", "json"])

    assert result.exit_code == 1
    events = [json.loads(line) for line in result.stdout.splitlines()]
    assert any(event["type"] == "approval_required" for event in events)
    assert events[-1]["type"] == "error"
    assert events[-1]["code"] == "approval_unavailable"
    assert "--approval readonly" in result.stderr
    assert "--approval auto" in result.stderr


def test_cli_approval_auto_runs_write_tool_without_prompt(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    _disable_memory_auto(workdir)
    fake_client = FakeHindsightClient()
    _patch_memory(monkeypatch, fake_client)
    fake = ScriptedChatModel(script=[_retain_call("c1"), AIMessage(content="已完成")])
    _patch_model(monkeypatch, fake)

    result = runner.invoke(app, ["记住我偏好 uv", "--approval", "auto"])

    assert result.exit_code == 0
    assert "已完成" in result.stdout
    assert fake_client.stored == ["用户偏好 uv"]
    records = _session_lines(_session_files(home_dir)[0])
    assert [record["type"] for record in records] == [
        "session_meta",
        "user_message",
        "tool_call",
        "tool_result",
        "assistant_message",
    ]
    assert records[2]["risk"] == "write"
    assert records[3]["ok"] is True


def test_cli_approval_readonly_hides_write_tool(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    _disable_memory_auto(workdir)
    fake_client = FakeHindsightClient()
    _patch_memory(monkeypatch, fake_client)
    fake = ScriptedChatModel(script=[AIMessage(content="回答")])
    _patch_model(monkeypatch, fake)

    result = runner.invoke(app, ["你好", "--approval", "readonly"])

    assert result.exit_code == 0
    assert "回答" in result.stdout
    assert "hindsight_retain" not in fake.bound_tool_names[-1]


def test_cli_approval_allow_via_callback(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    _disable_memory_auto(workdir)
    fake_client = FakeHindsightClient()
    _patch_memory(monkeypatch, fake_client)
    fake = ScriptedChatModel(script=[_retain_call("c1"), AIMessage(content="已完成")])
    _patch_model(monkeypatch, fake)
    asked = _patch_approval(monkeypatch, [ApprovalChoice.ALLOW])

    result = runner.invoke(app, ["记住我偏好 uv"])

    assert result.exit_code == 0
    assert "已完成" in result.stdout
    assert len(asked) == 1
    assert asked[0].tool == "hindsight_retain"
    assert "待写入内容：用户偏好 uv" in asked[0].summary
    assert fake_client.stored == ["用户偏好 uv"]
    records = _session_lines(_session_files(home_dir)[0])
    assert [record["type"] for record in records] == [
        "session_meta",
        "user_message",
        "tool_call",
        "approval",
        "tool_result",
        "assistant_message",
    ]
    assert records[3]["decision"] == "allow"


def test_cli_approval_deny_returns_structured_error_and_continues(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    _disable_memory_auto(workdir)
    fake_client = FakeHindsightClient()
    _patch_memory(monkeypatch, fake_client)
    fake = ScriptedChatModel(script=[_retain_call("c1"), AIMessage(content="已放弃写入")])
    _patch_model(monkeypatch, fake)
    asked = _patch_approval(monkeypatch, [ApprovalChoice.DENY])

    result = runner.invoke(app, ["记住我偏好 uv"])

    assert result.exit_code == 0
    assert "已放弃写入" in result.stdout
    assert len(asked) == 1
    assert fake_client.stored == []
    records = _session_lines(_session_files(home_dir)[0])
    approval = next(record for record in records if record["type"] == "approval")
    assert approval["decision"] == "deny"
    tool_result = next(record for record in records if record["type"] == "tool_result")
    assert tool_result["ok"] is False
    assert "用户拒绝了该工具调用" in tool_result["content"]


def test_cli_approval_remember_suppresses_second_prompt_in_same_turn(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    _disable_memory_auto(workdir)
    fake_client = FakeHindsightClient()
    _patch_memory(monkeypatch, fake_client)
    fake = ScriptedChatModel(
        script=[
            _write_call("c1", "a"),
            _write_call("c2", "b"),
            AIMessage(content="都写好了"),
        ]
    )
    _patch_model(monkeypatch, fake)
    asked = _patch_approval(monkeypatch, [ApprovalChoice.REMEMBER])

    result = runner.invoke(app, ["写两次同一个文件"])

    assert result.exit_code == 0
    assert "都写好了" in result.stdout
    assert len(asked) == 1
    assert (workdir / "notes.md").read_text(encoding="utf-8") == "b"


def test_cli_repl_runs_turn_with_approved_write(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    _disable_memory_auto(workdir)
    fake_client = FakeHindsightClient()
    _patch_memory(monkeypatch, fake_client)
    fake = ScriptedChatModel(script=[_retain_call("c1"), AIMessage(content="已完成")])
    _patch_model(monkeypatch, fake)
    asked = _patch_approval(monkeypatch, [ApprovalChoice.ALLOW])

    result = runner.invoke(app, [], input="记住我偏好 uv\n/exit\n")

    assert result.exit_code == 0
    assert "已完成" in result.stdout
    assert len(asked) == 1
    assert fake_client.stored == ["用户偏好 uv"]


def test_cli_invalid_approval_value_exits_2(monkeypatch: pytest.MonkeyPatch, workdir: Path) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    result = runner.invoke(app, ["你好", "--approval", "bogus"])
    assert result.exit_code == 2
    assert result.stdout == ""
