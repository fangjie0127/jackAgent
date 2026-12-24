from __future__ import annotations

import re

import pytest

from jackagent.core.agent import SYSTEM_PROMPT
from jackagent.core.context import ProjectContext, build_system_prompt
from jackagent.core.skills import (
    Mode,
    SkillName,
    load_skill_prompt,
    resolve_skill,
)


def test_explicit_modes_ignore_user_text() -> None:
    assert resolve_skill(Mode.CODE, "帮我排版一个合同") == SkillName.CODING
    assert resolve_skill(Mode.OFFICE, "修一下这个 python bug") == SkillName.OFFICE


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("帮我修一下这个 bug", SkillName.CODING),
        ("这段代码为什么报错", SkillName.CODING),
        ("用 pytest 跑一下", SkillName.CODING),
        ("帮我整理这个表格", SkillName.OFFICE),
        ("把这个 pdf 转成 docx", SkillName.OFFICE),
        ("帮我做一份幻灯片", SkillName.OFFICE),
        ("今天天气怎么样", SkillName.GENERAL),
    ],
)
def test_auto_mode_keyword_rules(text: str, expected: SkillName) -> None:
    assert resolve_skill(Mode.AUTO, text) == expected


def test_auto_mode_ascii_keyword_requires_word_boundary() -> None:
    assert resolve_skill(Mode.AUTO, "debugging my workflow") == SkillName.GENERAL
    assert resolve_skill(Mode.AUTO, "my workflow has a bug") == SkillName.CODING


def test_auto_mode_empty_text_falls_back_to_general() -> None:
    assert resolve_skill(Mode.AUTO, "") == SkillName.GENERAL


@pytest.mark.parametrize("skill", list(SkillName))
def test_skill_prompts_load_in_chinese_with_english_tool_names(skill: SkillName) -> None:
    prompt = load_skill_prompt(skill)
    assert prompt
    assert re.search(r"[\u4e00-\u9fff]", prompt) is not None


def test_default_system_prompt_is_chinese_with_english_tool_names() -> None:
    assert re.search(r"[\u4e00-\u9fff]", SYSTEM_PROMPT) is not None
    for name in (
        "read_file",
        "write_file",
        "edit_file",
        "run_shell",
        "ask_user",
        "web_search",
        "web_fetch",
    ):
        assert name in SYSTEM_PROMPT


def test_coding_skill_prompt_mentions_tools_and_verification() -> None:
    prompt = load_skill_prompt(SkillName.CODING)
    for name in (
        "ls",
        "glob",
        "grep",
        "read_file",
        "edit_file",
        "write_file",
        "run_shell",
        "write_todos",
    ):
        assert name in prompt
    assert "JACKAGENT.md" in prompt
    assert "AGENTS.md" in prompt
    assert "测试" in prompt


def test_office_skill_prompt_covers_input_output_and_preservation() -> None:
    prompt = load_skill_prompt(SkillName.OFFICE)
    assert "原始" in prompt
    assert "输出" in prompt
    assert "ask_user" in prompt


def test_office_skill_prompt_covers_write_flow_and_visual_check_loop() -> None:
    prompt = load_skill_prompt(SkillName.OFFICE)
    for name in (
        "office_view",
        "office_query",
        "office_validate",
        "office_render",
        "office_help",
        "office_create",
        "office_edit",
        "view_image",
    ):
        assert name in prompt
    for subcommand in ("add", "set", "remove", "batch", "merge", "raw-set"):
        assert subcommand in prompt
    assert "PDF" in prompt
    assert "issues" in prompt
    assert "stats" in prompt
    assert "PNG" in prompt
    assert "降级" in prompt
    assert "不得声称已进行视觉检查" in prompt


def test_build_system_prompt_injects_skill_between_base_and_project_instructions() -> None:
    context = ProjectContext(
        instructions="项目约定",
        instructions_source="JACKAGENT.md",
        instructions_truncated=False,
        git_summary=None,
    )
    prompt = build_system_prompt("基础提示", context, skill_prompt="技能提示")
    assert prompt.index("基础提示") < prompt.index("技能提示") < prompt.index("项目约定")


def test_build_system_prompt_without_skill_keeps_existing_output() -> None:
    context = ProjectContext(
        instructions=None,
        instructions_source=None,
        instructions_truncated=False,
        git_summary=None,
    )
    assert build_system_prompt("基础提示", context) == "基础提示"
