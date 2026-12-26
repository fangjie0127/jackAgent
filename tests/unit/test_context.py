from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from jackagent.config import Config
from jackagent.core.context import (
    GIT_STATUS_MAX_LINES,
    MAX_INSTRUCTION_CHARS,
    build_system_prompt,
    load_project_context,
)
from jackagent.core.runner import SessionRuntime
from jackagent.core.session import SessionStore
from jackagent.tools.ask_user import non_interactive_ask
from tests.unit.fakes import ScriptedChatModel


def test_jackagent_md_wins_and_agents_md_is_not_merged(workdir: Path) -> None:
    (workdir / "JACKAGENT.md").write_text("来自 JACKAGENT 的指令\n", encoding="utf-8")
    (workdir / "AGENTS.md").write_text("来自 AGENTS 的指令\n", encoding="utf-8")

    context = load_project_context(workdir)

    assert context.instructions is not None
    assert "来自 JACKAGENT 的指令" in context.instructions
    assert "来自 AGENTS 的指令" not in context.instructions
    assert context.instructions_source == "JACKAGENT.md"
    assert context.instructions_truncated is False


def test_agents_md_is_fallback_when_jackagent_md_absent(workdir: Path) -> None:
    (workdir / "AGENTS.md").write_text("来自 AGENTS 的指令\n", encoding="utf-8")

    context = load_project_context(workdir)

    assert context.instructions is not None
    assert "来自 AGENTS 的指令" in context.instructions
    assert context.instructions_source == "AGENTS.md"


def test_instructions_are_truncated_to_max_chars(workdir: Path) -> None:
    (workdir / "JACKAGENT.md").write_text("a" * (MAX_INSTRUCTION_CHARS + 50), encoding="utf-8")

    context = load_project_context(workdir)

    assert context.instructions == "a" * MAX_INSTRUCTION_CHARS
    assert context.instructions_truncated is True
    prompt = build_system_prompt("基础提示", context)
    assert "JACKAGENT.md" in prompt
    assert "截断" in prompt


def test_empty_instruction_file_is_ignored_gracefully(workdir: Path) -> None:
    (workdir / "JACKAGENT.md").write_text("   \n", encoding="utf-8")
    (workdir / "AGENTS.md").write_text("不应回退", encoding="utf-8")

    context = load_project_context(workdir)

    assert context.instructions is None
    assert context.instructions_source is None
    assert context.git_summary is None


def test_no_git_directory_skips_git_summary_without_error(workdir: Path) -> None:
    context = load_project_context(workdir)
    assert context.git_summary is None


def test_git_summary_includes_branch_and_limits_status_lines(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (workdir / ".git").mkdir()
    status_lines = [f" M file{i}.py" for i in range(GIT_STATUS_MAX_LINES + 10)]

    def fake_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if "branch" in command:
            return subprocess.CompletedProcess(command, 0, "main\n", "")
        if "status" in command:
            return subprocess.CompletedProcess(command, 0, "\n".join(status_lines) + "\n", "")
        return subprocess.CompletedProcess(command, 1, "", "error")

    monkeypatch.setattr(subprocess, "run", fake_run)

    context = load_project_context(workdir)

    assert context.git_summary is not None
    assert "main" in context.git_summary
    assert " M file0.py" in context.git_summary
    assert f" M file{GIT_STATUS_MAX_LINES - 1}.py" in context.git_summary
    assert f" M file{GIT_STATUS_MAX_LINES}.py" not in context.git_summary


def test_git_summary_returns_none_when_git_command_fails(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (workdir / ".git").mkdir()

    def fake_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError("git not found")

    monkeypatch.setattr(subprocess, "run", fake_run)

    assert load_project_context(workdir).git_summary is None


def test_git_subprocess_env_is_filtered_by_default_rule(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (workdir / ".git").mkdir()
    monkeypatch.setenv("GIT_PROBE_API_KEY", "dropped-secret")
    monkeypatch.setenv("git_probe_token", "dropped-token")
    monkeypatch.setenv("GIT_PROBE_PLAIN", "kept-plain")
    captured: list[dict[str, str]] = []

    def fake_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        env = kwargs.get("env")
        assert isinstance(env, dict)
        captured.append(env)
        return subprocess.CompletedProcess(command, 0, "main\n", "")

    monkeypatch.setattr(subprocess, "run", fake_run)

    assert load_project_context(workdir).git_summary is not None

    assert captured
    for env in captured:
        assert "GIT_PROBE_API_KEY" not in env
        assert "git_probe_token" not in env
        assert env["GIT_PROBE_PLAIN"] == "kept-plain"
        assert env["PATH"]


def test_runtime_system_prompt_includes_instructions_and_git_block(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (workdir / "JACKAGENT.md").write_text("项目约定：使用 uv 运行测试", encoding="utf-8")
    (workdir / ".git").mkdir()

    def fake_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if "branch" in command:
            return subprocess.CompletedProcess(command, 0, "feature/x\n", "")
        return subprocess.CompletedProcess(command, 0, "?? new_file.py\n", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    fake = ScriptedChatModel(script=[AIMessage(content="回答")])
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    runtime = SessionRuntime(
        config=Config(),
        session=session,
        model_name="m",
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=None,
    )

    list(runtime.run_turn("你好"))

    system_message = fake.seen_messages[0][0]
    assert isinstance(system_message.content, str)
    assert "项目约定：使用 uv 运行测试" in system_message.content
    assert "JACKAGENT.md" in system_message.content
    assert "feature/x" in system_message.content
    assert "?? new_file.py" in system_message.content
