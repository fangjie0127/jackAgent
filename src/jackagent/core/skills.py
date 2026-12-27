from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from importlib import resources
from pathlib import Path
from typing import Any, Optional

from deepagents.backends.protocol import BackendProtocol
from deepagents.middleware.skills import SkillsMiddleware, SkillsState, SkillsStateUpdate
from langchain_core.runnables import RunnableConfig
from langgraph.runtime import Runtime

USER_SKILLS_DIR = (".jackagent", "skills")
_FRONTMATTER_PATTERN = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_REQUIRED_FRONTMATTER_FIELDS = (
    ("name", re.compile(r"^name\s*:\s*\S", re.MULTILINE)),
    ("description", re.compile(r"^description\s*:\s*\S", re.MULTILINE)),
)
_NAME_VALUE_PATTERN = re.compile(r"^name\s*:\s*(.+?)\s*$", re.MULTILINE)
CUSTOM_SKILL_PRIORITY_NOTE = (
    "自定义 Skill 仅作按需补充；与系统提示词、Mode 内置 Skill、审批策略或工作区边界冲突时，"
    "以后者为准。"
)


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


@dataclass(frozen=True)
class CustomSkills:
    source: Path | None
    warnings: tuple[str, ...]


def custom_skills_dir() -> Path:
    return Path.home().joinpath(*USER_SKILLS_DIR)


def discover_custom_skills(skills_dir: Path | None = None) -> CustomSkills:
    root = custom_skills_dir() if skills_dir is None else skills_dir.expanduser()
    if not root.exists():
        return CustomSkills(None, ())
    if not root.is_dir():
        return CustomSkills(None, (f"自定义 Skills 路径 {root} 不是目录，已忽略。",))
    try:
        resolved = root.resolve()
        entries = sorted(resolved.iterdir(), key=lambda entry: entry.name)
    except OSError as exc:
        return CustomSkills(None, (f"无法读取自定义 Skills 目录 {root}：{exc}；已跳过。",))
    warnings: list[str] = []
    has_valid_skill = False
    for entry in entries:
        if entry.name.startswith(".") or not entry.is_dir():
            continue
        problem = _skill_dir_problem(entry)
        if problem is None:
            has_valid_skill = True
            continue
        warnings.append(f"自定义 Skill 目录 {entry} 无效：{problem}；已跳过。")
    source = resolved if has_valid_skill else None
    return CustomSkills(source, tuple(warnings))


def _skill_dir_problem(skill_dir: Path) -> str | None:
    skill_file = skill_dir / "SKILL.md"
    if not skill_file.is_file():
        return "缺少 SKILL.md"
    try:
        content = skill_file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return f"无法读取 SKILL.md：{exc}"
    match = _FRONTMATTER_PATTERN.match(content)
    if match is None:
        return "SKILL.md 缺少有效的 YAML frontmatter"
    frontmatter = match.group(1)
    missing = [
        name
        for name, pattern in _REQUIRED_FRONTMATTER_FIELDS
        if pattern.search(frontmatter) is None
    ]
    if missing:
        return f"SKILL.md frontmatter 缺少必填字段 {'、'.join(missing)}"
    name_match = _NAME_VALUE_PATTERN.search(frontmatter)
    declared_name = "" if name_match is None else _unquote(name_match.group(1))
    if declared_name != skill_dir.name:
        return f"frontmatter 中 name '{declared_name}' 与目录名 '{skill_dir.name}' 不一致"
    return None


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1]
    return value


def _any_keyword_matches(text: str, keywords: Iterable[str]) -> bool:
    return any(_keyword_matches(text, keyword) for keyword in keywords)


def _keyword_matches(lowered_text: str, keyword: str) -> bool:
    lowered_keyword = keyword.lower()
    if lowered_keyword.isascii():
        pattern = rf"(?<![a-z0-9_]){re.escape(lowered_keyword)}(?![a-z0-9_])"
        return re.search(pattern, lowered_text) is not None
    return lowered_keyword in lowered_text


class SkillsMetadataCache:
    def __init__(self) -> None:
        self._update: SkillsStateUpdate | None = None

    def get(self) -> SkillsStateUpdate | None:
        return self._update

    def set(self, update: SkillsStateUpdate) -> None:
        self._update = update


class CachingSkillsMiddleware(SkillsMiddleware):
    def __init__(
        self,
        *,
        backend: BackendProtocol,
        sources: Sequence[str],
        cache: SkillsMetadataCache,
    ) -> None:
        super().__init__(backend=backend, sources=sources)
        self._cache = cache

    @property
    def name(self) -> str:
        return "SkillsMiddleware"

    def before_agent(
        self,
        state: SkillsState,
        runtime: Runtime,
        config: Optional[RunnableConfig] = None,  # noqa: UP045
    ) -> Any:
        if state.get("skills_metadata") is not None:
            return None
        cached = self._cache.get()
        if cached is not None:
            return cached
        update = super().before_agent(state, runtime, config or {})
        if update is not None:
            self._cache.set(update)
        return update

    async def abefore_agent(
        self,
        state: SkillsState,
        runtime: Runtime,
        config: Optional[RunnableConfig] = None,  # noqa: UP045
    ) -> Any:
        if state.get("skills_metadata") is not None:
            return None
        cached = self._cache.get()
        if cached is not None:
            return cached
        update = await super().abefore_agent(state, runtime, config or {})
        if update is not None:
            self._cache.set(update)
        return update
