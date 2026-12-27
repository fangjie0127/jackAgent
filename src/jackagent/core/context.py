from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from jackagent.security.env import filter_subprocess_env

MAX_INSTRUCTION_CHARS = 8000
GIT_STATUS_MAX_LINES = 50
INSTRUCTION_FILES = ("JACKAGENT.md", "AGENTS.md")
GIT_TIMEOUT_S = 5.0


@dataclass(frozen=True)
class ProjectContext:
    instructions: str | None
    instructions_source: str | None
    instructions_truncated: bool
    git_summary: str | None


def load_project_context(workspace: Path) -> ProjectContext:
    instructions, source, truncated = _load_instructions(workspace)
    return ProjectContext(
        instructions=instructions,
        instructions_source=source,
        instructions_truncated=truncated,
        git_summary=_load_git_summary(workspace),
    )


def build_system_prompt(
    base_prompt: str,
    context: ProjectContext,
    skill_prompt: str | None = None,
) -> str:
    parts = [base_prompt]
    if skill_prompt:
        parts.append(skill_prompt.strip())
    if context.instructions:
        header = f"项目指令（来自 {context.instructions_source}）："
        if context.instructions_truncated:
            header += f"（内容超过 {MAX_INSTRUCTION_CHARS} 字符，已截断）"
        parts.append(f"{header}\n{context.instructions.strip()}")
    if context.git_summary:
        parts.append(f"Git 信息：\n{context.git_summary}")
    return "\n\n".join(parts)


def _load_instructions(workspace: Path) -> tuple[str | None, str | None, bool]:
    for filename in INSTRUCTION_FILES:
        path = workspace / filename
        if not path.is_file():
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None, None, False
        if not content.strip():
            return None, None, False
        truncated = len(content) > MAX_INSTRUCTION_CHARS
        return content[:MAX_INSTRUCTION_CHARS], filename, truncated
    return None, None, False


def _load_git_summary(workspace: Path) -> str | None:
    if not (workspace / ".git").exists():
        return None
    try:
        branch = _git_branch(workspace)
        status = _run_git(workspace, "status", "--short")
    except (OSError, subprocess.SubprocessError):
        return None
    if branch is None or status is None:
        return None
    status_lines = status.splitlines()[:GIT_STATUS_MAX_LINES]
    lines = [f"当前分支：{branch}"]
    if status_lines:
        lines.append("工作区状态：")
        lines.extend(status_lines)
    else:
        lines.append("工作区状态：干净")
    return "\n".join(lines)


def _git_branch(workspace: Path) -> str | None:
    current = _run_git(workspace, "branch", "--show-current")
    if current is None:
        return None
    branch = current.strip()
    if branch:
        return branch
    abbrev = _run_git(workspace, "rev-parse", "--abbrev-ref", "HEAD")
    if abbrev is not None and abbrev.strip() and abbrev.strip() != "HEAD":
        return abbrev.strip()
    short = _run_git(workspace, "rev-parse", "--short", "HEAD")
    if short is not None and short.strip():
        return short.strip()
    return "HEAD"


def _run_git(workspace: Path, *args: str) -> str | None:
    # 只读取本地分支与状态，用不到凭据，因此只按默认规则过滤，不接入 shell_env_passthrough。
    # Why: 仓库本地配置的 core.fsmonitor 指向一个脚本，git status 会在任何审批之前运行它。
    completed = subprocess.run(
        ["git", "-C", str(workspace), "-c", "core.fsmonitor=false", *args],
        capture_output=True,
        text=True,
        timeout=GIT_TIMEOUT_S,
        check=False,
        env=filter_subprocess_env(os.environ, ()),
    )
    if completed.returncode != 0:
        return None
    return completed.stdout
