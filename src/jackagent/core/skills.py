from __future__ import annotations

import re
from collections.abc import Iterable
from enum import StrEnum
from importlib import resources


class Mode(StrEnum):
    AUTO = "auto"
    CODE = "code"
    OFFICE = "office"


class SkillName(StrEnum):
    CODING = "coding"
    OFFICE = "office"
    GENERAL = "general"


EXPLICIT_MODE_SKILLS: dict[Mode, SkillName] = {
    Mode.CODE: SkillName.CODING,
    Mode.OFFICE: SkillName.OFFICE,
}

AUTO_KEYWORD_RULES: tuple[tuple[SkillName, tuple[str, ...]], ...] = (
    (
        SkillName.CODING,
        (
            "bug",
            "报错",
            "代码",
            "函数",
            "编译",
            "测试",
            "调试",
            "重构",
            "git",
            "pytest",
            "traceback",
            "python",
            "脚本",
        ),
    ),
    (
        SkillName.OFFICE,
        (
            "文档",
            "表格",
            "excel",
            "word",
            "ppt",
            "pptx",
            "docx",
            "xlsx",
            "pdf",
            "幻灯片",
            "合同",
            "排版",
            "csv",
            "报表",
        ),
    ),
)


def resolve_skill(mode: Mode, user_text: str) -> SkillName:
    explicit = EXPLICIT_MODE_SKILLS.get(mode)
    if explicit is not None:
        return explicit
    lowered = user_text.lower()
    for skill, keywords in AUTO_KEYWORD_RULES:
        if _any_keyword_matches(lowered, keywords):
            return skill
    return SkillName.GENERAL


def load_skill_prompt(skill: SkillName) -> str:
    prompt_file = resources.files("jackagent.skills").joinpath(f"{skill.value}.md")
    return prompt_file.read_text(encoding="utf-8").strip()


def _any_keyword_matches(text: str, keywords: Iterable[str]) -> bool:
    return any(_keyword_matches(text, keyword) for keyword in keywords)


def _keyword_matches(lowered_text: str, keyword: str) -> bool:
    lowered_keyword = keyword.lower()
    if lowered_keyword.isascii():
        pattern = rf"(?<![a-z0-9_]){re.escape(lowered_keyword)}(?![a-z0-9_])"
        return re.search(pattern, lowered_text) is not None
    return lowered_keyword in lowered_text
