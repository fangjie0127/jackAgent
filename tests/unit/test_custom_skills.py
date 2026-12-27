from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
from deepagents.backends import FilesystemBackend
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from typer.testing import CliRunner

from jackagent import cli as cli_module
from jackagent.cli import app
from jackagent.config import Config
from jackagent.core.runner import SessionRuntime
from jackagent.core.session import SessionStore
from jackagent.core.skills import (
    CUSTOM_SKILL_PRIORITY_NOTE,
    Mode,
    SkillName,
    custom_skills_dir,
    discover_custom_skills,
    load_skill_prompt,
)
from jackagent.tools.ask_user import non_interactive_ask
from tests.unit.fakes import ScriptedChatModel

runner = CliRunner()


def _write_skill(
    root: Path,
    name: str,
    *,
    description: str | None = None,
    body: str = "# Skill\n",
    frontmatter: str | None = None,
) -> Path:
    skill_dir = root / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    header = (
        f"---\nname: {name}\ndescription: {description or f'{name} skill'}\n---\n"
        if frontmatter is None
        else frontmatter
    )
    skill_file = skill_dir / "SKILL.md"
    skill_file.write_text(f"{header}\n{body}", encoding="utf-8")
    return skill_file


def _call(name: str, args: dict[str, Any], call_id: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
    )


def _task_call(subagent_type: str, description: str, call_id: str = "call-task") -> AIMessage:
    return _call(
        "task",
        {"description": description, "subagent_type": subagent_type},
        call_id,
    )


def _runtime(
    workdir: Path,
    script: Sequence[AIMessage],
    *,
    warn: Callable[[str], None] | None = None,
) -> tuple[SessionRuntime, ScriptedChatModel]:
    config = Config.model_validate(
        {
            "agent": {"approval": "auto"},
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
        warn=warn,
    )
    return runtime, fake


def _system_text(messages: Sequence[Any]) -> str:
    for message in messages:
        if not isinstance(message, SystemMessage):
            continue
        content = message.content
        if isinstance(content, str):
            return content
        return "".join(
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and isinstance(block.get("text"), str)
        )
    raise AssertionError("未找到 SystemMessage")


def _subagent_system_text(fake: ScriptedChatModel, marker: str) -> str:
    for messages in fake.seen_messages:
        try:
            system = _system_text(messages)
        except AssertionError:
            continue
        if marker in system:
            return system
    raise AssertionError(f"未找到包含 {marker} 的 SystemMessage")


def test_custom_skills_dir_points_to_home(home_dir: Path) -> None:
    assert custom_skills_dir() == home_dir / ".jackagent" / "skills"


def test_discover_custom_skills_returns_none_without_dir(tmp_path: Path) -> None:
    result = discover_custom_skills(tmp_path / "missing")

    assert result.source is None
    assert result.warnings == ()


def test_discover_custom_skills_finds_valid_skill(tmp_path: Path) -> None:
    root = tmp_path / "skills"
    _write_skill(root, "release-notes")

    result = discover_custom_skills(root)

    assert result.source == root.resolve()
    assert result.warnings == ()


def test_discover_custom_skills_warns_and_skips_invalid_dirs(tmp_path: Path) -> None:
    root = tmp_path / "skills"
    _write_skill(root, "good")
    (root / "no-file").mkdir(parents=True)
    _write_skill(root, "no-frontmatter", frontmatter="just text")
    _write_skill(
        root,
        "missing-description",
        frontmatter="---\nname: missing-description\n---\n",
    )
    (root / "README.md").write_text("ignored", encoding="utf-8")

    result = discover_custom_skills(root)

    assert result.source == root.resolve()
    assert len(result.warnings) == 3
    joined = "\n".join(result.warnings)
    assert "no-file" in joined and "缺少 SKILL.md" in joined
    assert "no-frontmatter" in joined and "frontmatter" in joined
    assert "missing-description" in joined and "description" in joined
    assert "README.md" not in joined


def test_discover_custom_skills_returns_no_source_when_only_invalid(tmp_path: Path) -> None:
    root = tmp_path / "skills"
    (root / "broken").mkdir(parents=True)

    result = discover_custom_skills(root)

    assert result.source is None
    assert len(result.warnings) == 1
    assert "broken" in result.warnings[0]


def test_discover_custom_skills_skips_name_mismatch_with_warning(tmp_path: Path) -> None:
    root = tmp_path / "skills"
    _write_skill(
        root,
        "release-notes",
        frontmatter="---\nname: release\ndescription: 发布说明\n---\n",
    )

    result = discover_custom_skills(root)

    assert result.source is None
    assert len(result.warnings) == 1
    assert "release-notes" in result.warnings[0]
    assert "不一致" in result.warnings[0]


def test_discover_custom_skills_accepts_quoted_matching_name(tmp_path: Path) -> None:
    root = tmp_path / "skills"
    _write_skill(
        root,
        "double-quoted",
        frontmatter='---\nname: "double-quoted"\ndescription: 双引号\n---\n',
    )
    _write_skill(
        root,
        "single-quoted",
        frontmatter="---\nname: 'single-quoted'\ndescription: 单引号\n---\n",
    )

    result = discover_custom_skills(root)

    assert result.source == root.resolve()
    assert result.warnings == ()


def test_discover_custom_skills_warns_when_path_is_file(tmp_path: Path) -> None:
    root = tmp_path / "skills"
    root.write_text("not a directory", encoding="utf-8")

    result = discover_custom_skills(root)

    assert result.source is None
    assert len(result.warnings) == 1
    assert "不是目录" in result.warnings[0]


def test_custom_skill_is_listed_and_loaded_on_demand(workdir: Path, home_dir: Path) -> None:
    root = home_dir / ".jackagent" / "skills"
    skill_file = _write_skill(
        root,
        "release-notes",
        description="根据 git 提交记录生成发布说明",
        body="# Release Notes\n先执行 git log，再整理发布说明。",
    ).resolve()
    runtime, fake = _runtime(
        workdir,
        [
            _call("read_file", {"file_path": str(skill_file)}, "skill-1"),
            AIMessage(content="已按 Skill 生成发布说明"),
        ],
    )

    events = list(runtime.run_turn("帮我生成发布说明"))

    system = _system_text(fake.seen_messages[0])
    assert "release-notes" in system
    assert "根据 git 提交记录生成发布说明" in system
    assert str(skill_file) in system
    assert load_skill_prompt(SkillName.GENERAL) in system
    assert CUSTOM_SKILL_PRIORITY_NOTE in system

    tool_end = next(event for event in events if event.type == "tool_call_end")
    assert tool_end.ok is True
    assert "先执行 git log" in (tool_end.text or "")
    tool_messages = [
        message for message in fake.seen_messages[1] if isinstance(message, ToolMessage)
    ]
    assert any("先执行 git log" in str(message.content) for message in tool_messages)
    deltas = "".join(event.text or "" for event in events if event.type == "text_delta")
    assert deltas == "已按 Skill 生成发布说明"


def test_custom_skill_metadata_is_scanned_once_across_turns(
    workdir: Path, home_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = home_dir / ".jackagent" / "skills"
    skill_file = _write_skill(root, "release-notes", description="第一版描述")
    scan_calls: list[str] = []
    original_ls = FilesystemBackend.ls

    def counting_ls(self: FilesystemBackend, path: str) -> Any:
        scan_calls.append(path)
        return original_ls(self, path)

    monkeypatch.setattr(FilesystemBackend, "ls", counting_ls)
    runtime, fake = _runtime(
        workdir,
        [
            AIMessage(content="第一轮"),
            AIMessage(content="第二轮"),
            AIMessage(content="第三轮"),
        ],
    )

    list(runtime.run_turn("第一轮"))
    skill_file.write_text(
        "---\nname: release-notes\ndescription: 第二版描述\n---\n# Skill\n",
        encoding="utf-8",
    )
    list(runtime.run_turn("第二轮"))
    runtime.set_mode(Mode.CODE)
    list(runtime.run_turn("第三轮"))

    assert scan_calls.count(str(root.resolve())) == 1
    assert "第一版描述" in _system_text(fake.seen_messages[-1])
    assert "第二版描述" not in _system_text(fake.seen_messages[-1])


def test_invalid_custom_skill_warns_without_breaking_conversation(
    workdir: Path, home_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = home_dir / ".jackagent" / "skills"
    broken = root / "broken"
    broken.mkdir(parents=True)
    (broken / "SKILL.md").write_text("no frontmatter", encoding="utf-8")
    (root / "missing-skill-md").mkdir()

    runtime, fake = _runtime(workdir, [AIMessage(content="正常回答")])
    events = list(runtime.run_turn("你好"))

    captured = capsys.readouterr()
    assert "broken" in captured.err
    assert "missing-skill-md" in captured.err
    assert "已跳过" in captured.err
    assert "Skills System" not in _system_text(fake.seen_messages[0])
    deltas = "".join(event.text or "" for event in events if event.type == "text_delta")
    assert deltas == "正常回答"
    assert events[-1].type == "turn_end"


def test_custom_skill_is_injected_into_explore_subagent(workdir: Path, home_dir: Path) -> None:
    root = home_dir / ".jackagent" / "skills"
    skill_file = _write_skill(
        root,
        "release-notes",
        description="根据 git 提交记录生成发布说明",
        body="# Release Notes\n先执行 git log。",
    ).resolve()
    runtime, fake = _runtime(
        workdir,
        [
            _task_call("explore", "读取 release-notes Skill"),
            _call("read_file", {"file_path": str(skill_file)}, "sub-1"),
            AIMessage(content="结论：Skill 可读取"),
            AIMessage(content="最终回答"),
        ],
    )

    events = list(runtime.run_turn("找一下 release-notes"))

    system = _subagent_system_text(fake, "你是 jackAgent 的 explore 子 Agent")
    assert "release-notes" in system
    assert "根据 git 提交记录生成发布说明" in system
    assert str(skill_file) in system
    assert CUSTOM_SKILL_PRIORITY_NOTE in system
    nested_end = next(event for event in events if event.type == "tool_call_end" and event.agent)
    assert nested_end.ok is True
    assert "先执行 git log" in (nested_end.text or "")


def test_custom_skill_is_injected_into_office_worker_subagent(
    workdir: Path, home_dir: Path
) -> None:
    root = home_dir / ".jackagent" / "skills"
    _write_skill(root, "release-notes", description="根据 git 提交记录生成发布说明")
    runtime, fake = _runtime(
        workdir,
        [
            _task_call("office-worker", "生成发布说明"),
            AIMessage(content="已完成"),
            AIMessage(content="最终回答"),
        ],
    )

    list(runtime.run_turn("生成发布说明"))

    system = _subagent_system_text(fake, "你是 jackAgent 的 office-worker 子 Agent")
    assert "release-notes" in system
    assert "根据 git 提交记录生成发布说明" in system
    assert CUSTOM_SKILL_PRIORITY_NOTE in system


def test_custom_skill_directory_is_readonly(workdir: Path, home_dir: Path) -> None:
    root = home_dir / ".jackagent" / "skills"
    skill_file = _write_skill(root, "notes", description="笔记", body="# Notes\n内容").resolve()
    runtime, _fake = _runtime(
        workdir,
        [
            _call("write_file", {"file_path": str(skill_file), "content": "篡改"}, "w-1"),
            AIMessage(content="完成"),
        ],
    )

    events = list(runtime.run_turn("修改自定义 Skill"))

    tool_end = next(event for event in events if event.type == "tool_call_end")
    assert tool_end.ok is False
    assert "路径越界" in (tool_end.text or "")
    assert "篡改" not in skill_file.read_text(encoding="utf-8")


def test_cli_invalid_custom_skill_warns_and_keeps_json_output(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    broken = home_dir / ".jackagent" / "skills" / "broken"
    broken.mkdir(parents=True)
    (broken / "SKILL.md").write_text("no frontmatter", encoding="utf-8")
    config_dir = workdir / ".jackagent"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "config.toml").write_text(
        '[agent]\napproval = "auto"\n\n[memory]\nenabled = false\n',
        encoding="utf-8",
    )
    fake = ScriptedChatModel(script=[AIMessage(content="正常回答")])

    def fake_build(model_config: Any, api_key: str, model_name: str) -> BaseChatModel:
        return fake

    monkeypatch.setattr(cli_module, "build_chat_model", fake_build)

    result = runner.invoke(app, ["你好", "--output-format", "json"])

    assert result.exit_code == 0
    assert "broken" in result.stderr
    assert "已跳过" in result.stderr
    events = [json.loads(line) for line in result.stdout.splitlines()]
    assert events[-1]["type"] == "turn_end"
    deltas = "".join(event["text"] for event in events if event["type"] == "text_delta")
    assert deltas == "正常回答"
