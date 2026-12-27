from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from typer.testing import CliRunner

from jackagent import cli as cli_module
from jackagent.cli import app
from jackagent.config import Config, load_config
from jackagent.core.runner import SessionRuntime
from jackagent.core.session import SessionStore
from jackagent.core.skills import Mode, SkillName, load_skill_prompt
from jackagent.security.trust import remember_project_trust
from jackagent.tools.ask_user import non_interactive_ask
from jackagent.ui.render import TextRenderer
from jackagent.ui.repl import InputFn, run_repl
from tests.unit.fakes import ScriptedChatModel

runner = CliRunner()


def _runtime(
    workdir: Path,
    script: Sequence[AIMessage],
    *,
    mode: str = "auto",
) -> tuple[SessionRuntime, ScriptedChatModel]:
    config = Config.model_validate(
        {
            "agent": {"mode": mode, "approval": "auto"},
            "memory": {"auto_recall": False, "auto_retain": False},
        }
    )
    fake = ScriptedChatModel(script=list(script))
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    runtime = SessionRuntime(
        config=config,
        session=session,
        model_name="m",
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=None,
    )
    return runtime, fake


def test_runtime_auto_mode_starts_as_general(workdir: Path) -> None:
    runtime, _fake = _runtime(workdir, [])

    assert runtime.mode == Mode.AUTO
    assert runtime.active_skill == SkillName.GENERAL


def test_auto_mode_selects_skill_prompt_from_user_text(workdir: Path) -> None:
    runtime, fake = _runtime(
        workdir,
        [AIMessage(content="第一轮回答"), AIMessage(content="第二轮回答")],
    )

    list(runtime.run_turn("帮我修一下这个 python bug"))
    assert runtime.active_skill.value == "coding"
    coding_system = str(fake.seen_messages[0][0].content)
    assert load_skill_prompt(SkillName.CODING) in coding_system
    assert load_skill_prompt(SkillName.GENERAL) not in coding_system

    list(runtime.run_turn("帮我整理这个表格"))
    assert runtime.active_skill.value == "office"
    office_system = str(fake.seen_messages[-1][0].content)
    assert load_skill_prompt(SkillName.OFFICE) in office_system
    assert load_skill_prompt(SkillName.CODING) not in office_system


@pytest.mark.parametrize(
    ("mode", "expected_skill", "text", "other_skill"),
    [
        ("code", SkillName.CODING, "帮我整理这个表格", SkillName.OFFICE),
        ("office", SkillName.OFFICE, "修一下这个 python bug", SkillName.CODING),
    ],
)
def test_explicit_mode_keeps_skill_prompt_regardless_of_text(
    workdir: Path,
    mode: str,
    expected_skill: SkillName,
    text: str,
    other_skill: SkillName,
) -> None:
    runtime, fake = _runtime(workdir, [AIMessage(content="回答")], mode=mode)
    assert runtime.mode == Mode(mode)
    assert runtime.active_skill == expected_skill

    list(runtime.run_turn(text))

    assert runtime.active_skill == expected_skill
    system = str(fake.seen_messages[-1][0].content)
    assert load_skill_prompt(expected_skill) in system
    assert load_skill_prompt(other_skill) not in system


def test_set_mode_switches_system_prompt_and_keeps_bound_tools(workdir: Path) -> None:
    runtime, fake = _runtime(
        workdir,
        [AIMessage(content="第一轮"), AIMessage(content="第二轮")],
        mode="code",
    )
    list(runtime.run_turn("第一轮问题"))
    before_tools = sorted(fake.bound_tool_names[-1])
    assert load_skill_prompt(SkillName.CODING) in str(fake.seen_messages[-1][0].content)

    runtime.set_mode(Mode.OFFICE)
    assert runtime.mode == Mode.OFFICE
    assert runtime.active_skill == SkillName.OFFICE

    list(runtime.run_turn("第二轮问题"))
    assert sorted(fake.bound_tool_names[-1]) == before_tools
    assert all(sorted(names) == before_tools for names in fake.bound_tool_names)
    after_system = str(fake.seen_messages[-1][0].content)
    assert load_skill_prompt(SkillName.OFFICE) in after_system
    assert load_skill_prompt(SkillName.CODING) not in after_system


def test_auto_skill_switch_keeps_bound_tools_identical(workdir: Path) -> None:
    runtime, fake = _runtime(
        workdir,
        [AIMessage(content="一般回答"), AIMessage(content="编码回答")],
    )

    list(runtime.run_turn("你好"))
    assert runtime.active_skill.value == "general"
    list(runtime.run_turn("帮我修一下这个 bug"))
    assert runtime.active_skill.value == "coding"

    assert len(fake.bound_tool_names) >= 2
    expected = sorted(fake.bound_tool_names[0])
    assert all(sorted(names) == expected for names in fake.bound_tool_names)
    assert "run_shell" in expected
    assert "edit_file" in expected


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _write_trusted(path: Path, text: str) -> Path:
    written = _write(path, text)
    remember_project_trust(written)
    return written


def _patch_model(monkeypatch: pytest.MonkeyPatch, fake: ScriptedChatModel) -> None:
    def fake_build(model_config: Any, api_key: str, model_name: str) -> BaseChatModel:
        return fake

    monkeypatch.setattr(cli_module, "build_chat_model", fake_build)


def test_cli_mode_applies_for_run_without_writing_config(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    config_path = _write(
    monkeypatch.setenv("DEEPSEEK_API_KEY", "dummy")
    config_path = _write_trusted(
        workdir / ".jackagent" / "config.toml",
        "[memory]\nenabled = false\n",
    )
    fake = ScriptedChatModel(script=[AIMessage(content="回答")])
    _patch_model(monkeypatch, fake)

    result = runner.invoke(app, ["你好", "--mode", "code"])

    assert result.exit_code == 0
    assert "回答" in result.stdout
    assert load_skill_prompt(SkillName.CODING) in str(fake.seen_messages[-1][0].content)
    assert "mode" not in config_path.read_text(encoding="utf-8")
    assert load_config(cwd=workdir).agent.mode == "auto"


def test_cli_mode_does_not_overwrite_approval(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    _write(
    monkeypatch.setenv("DEEPSEEK_API_KEY", "dummy")
    _write_trusted(
        workdir / ".jackagent" / "config.toml",
        '[agent]\napproval = "readonly"\n\n[memory]\nenabled = false\n',
    )
    fake = ScriptedChatModel(script=[AIMessage(content="回答")])
    _patch_model(monkeypatch, fake)

    result = runner.invoke(app, ["你好", "--mode", "office"])

    assert result.exit_code == 0
    assert load_skill_prompt(SkillName.OFFICE) in str(fake.seen_messages[-1][0].content)
    bound = set(fake.bound_tool_names[-1])
    assert "write_file" not in bound
    assert "run_shell" not in bound


def test_cli_approval_and_mode_overrides_combine(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    _write(
    monkeypatch.setenv("DEEPSEEK_API_KEY", "dummy")
    _write_trusted(
        workdir / ".jackagent" / "config.toml",
        '[agent]\napproval = "readonly"\n\n[memory]\nenabled = false\n',
    )
    fake = ScriptedChatModel(script=[AIMessage(content="回答")])
    _patch_model(monkeypatch, fake)

    result = runner.invoke(app, ["你好", "--approval", "auto", "--mode", "code"])

    assert result.exit_code == 0
    assert load_skill_prompt(SkillName.CODING) in str(fake.seen_messages[-1][0].content)
    bound = set(fake.bound_tool_names[-1])
    assert "write_file" in bound
    assert "run_shell" in bound


def test_cli_invalid_mode_value_exits_2(monkeypatch: pytest.MonkeyPatch, workdir: Path) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")

    result = runner.invoke(app, ["你好", "--mode", "bogus"])

    assert result.exit_code == 2
    assert result.stdout == ""


def _input_fn(lines: list[str]) -> InputFn:
    remaining = list(lines)

    def read(prompt: str) -> str | None:
        if not remaining:
            return None
        return remaining.pop(0)

    return read


def _repl_runtime(session: Any, fake: ScriptedChatModel) -> SessionRuntime:
    config = Config.model_validate(
        {
            "agent": {"mode": "auto", "approval": "auto"},
            "memory": {"auto_recall": False, "auto_retain": False},
        }
    )
    return SessionRuntime(
        config=config,
        session=session,
        model_name=session.meta.model,
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=None,
    )


def test_repl_mode_help_show_switch_and_invalid(
    home_dir: Path, workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    runtime = _repl_runtime(session, ScriptedChatModel(script=[]))

    run_repl(
        runtime,
        TextRenderer(),
        _input_fn(
            [
                "/help",
                "/mode",
                "/mode code",
                "/mode",
                "/mode bogus",
                "/mode office",
                "/mode",
                "/exit",
            ]
        ),
        project_trust=None,
    )

    captured = capsys.readouterr()
    assert "/mode" in captured.out
    assert "当前模式：auto；生效 Skill：general" in captured.out
    assert "已切换模式为 code；生效 Skill：coding" in captured.out
    assert "当前模式：code；生效 Skill：coding" in captured.out
    assert "无效的模式：bogus" in captured.err
    assert "已切换模式为 office；生效 Skill：office" in captured.out
    assert "当前模式：office；生效 Skill：office" in captured.out
    assert runtime.mode == Mode.OFFICE
    assert runtime.active_skill == SkillName.OFFICE


def test_repl_mode_switch_changes_prompt_and_keeps_bound_tools(
    home_dir: Path, workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    fake = ScriptedChatModel(
        script=[AIMessage(content="第一轮回答"), AIMessage(content="第二轮回答")]
    )
    runtime = _repl_runtime(session, fake)

    run_repl(
        runtime,
        TextRenderer(),
        _input_fn(["/mode code", "第一轮问题", "/mode office", "第二轮问题", "/exit"]),
        project_trust=None,
    )

    captured = capsys.readouterr()
    assert "已切换模式为 code" in captured.out
    assert "已切换模式为 office" in captured.out
    assert load_skill_prompt(SkillName.CODING) in str(fake.seen_messages[0][0].content)
    assert load_skill_prompt(SkillName.OFFICE) in str(fake.seen_messages[-1][0].content)
    assert len(fake.bound_tool_names) >= 2
    expected = sorted(fake.bound_tool_names[0])
    assert all(sorted(names) == expected for names in fake.bound_tool_names)
