from __future__ import annotations

import json
import sys
from collections.abc import Callable, Sequence
from typing import Any

from jackagent.security.trust import ConfigChange, ProjectTrust, TrustChoice, TrustStatus

UNSET_LABEL = "（未设置）"
CHANGES_TITLE = "相对「全局配置 + 默认值」的变化（敏感值已脱敏）："
NO_CHANGES_TEXT = "与「全局配置 + 默认值」没有差异。"
IGNORED_TEXT = "不信任：本次忽略项目配置，只使用全局配置与默认值。"
CHOICES_TEXT = "请选择：[1] 不信任（默认，回车）  [2] 信任仅本次  [3] 信任并记住"


def format_config_changes(changes: Sequence[ConfigChange]) -> list[str]:
    if not changes:
        return [NO_CHANGES_TEXT]
    lines = [CHANGES_TITLE]
    for change in changes:
        line = f"  {change.key}: {_format_value(change.before)} → {_format_value(change.after)}"
        if change.consequence:
            line = f"{line}（{change.consequence}）"
        lines.append(line)
    return lines


def format_trust_prompt(trust: ProjectTrust, changes: Sequence[ConfigChange]) -> str:
    lines = [
        "",
        "[项目配置] 发现项目级配置，加载前需要确认：",
        f"路径：{trust.path}",
        _format_status(trust),
        *format_config_changes(changes),
        IGNORED_TEXT,
        CHOICES_TEXT,
        "> ",
    ]
    return "\n".join(lines)


def parse_trust_choice(text: str) -> TrustChoice | None:
    normalized = text.strip().lower()
    if normalized in {"", "1", "n", "no", "不信任"}:
        return TrustChoice.DISTRUST
    if normalized in {"2", "this-run", "this_run", "信任仅本次", "仅本次"}:
        return TrustChoice.THIS_RUN
    if normalized in {"3", "remember", "记住", "信任并记住"}:
        return TrustChoice.REMEMBER
    return None


def interactive_trust_confirmation(
    trust: ProjectTrust,
    changes: Sequence[ConfigChange],
    *,
    read_line: Callable[[], str] | None = None,
    write: Callable[[str], object] | None = None,
) -> TrustChoice:
    reader = sys.stdin.readline if read_line is None else read_line
    writer = sys.stderr.write if write is None else write
    while True:
        writer(format_trust_prompt(trust, changes))
        line = reader()
        if line == "":
            return TrustChoice.DISTRUST
        choice = parse_trust_choice(line)
        if choice is not None:
            return choice
        writer("输入无效，请输入 1、2 或 3（直接回车视为不信任）。\n")


def _format_status(trust: ProjectTrust) -> str:
    if trust.status is TrustStatus.CHANGED:
        trusted_at = trust.trusted_at or "未知"
        return f"状态：上次信任后改过（上次信任时间 {trusted_at}），需要重新确认。"
    return "状态：尚未信任。"


def _format_value(value: Any) -> str:
    if value is None:
        return UNSET_LABEL
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)
