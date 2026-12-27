from __future__ import annotations

import json
import sys
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from jackagent.security.trust import ConfigChange, ProjectTrust, TrustChoice, TrustStatus

UNSET_LABEL = "（未设置）"
BASELINE = "「全局配置 + 默认值」"
BASELINE_WITH_CLI = "「全局配置 + 默认值 + 命令行参数」"
IGNORED_TEXT = "不信任：本次忽略项目配置，只使用全局配置与默认值。"
CHOICES_TEXT = "请选择：[1] 不信任（默认，回车）  [2] 信任仅本次  [3] 信任并记住"
TRUSTED_HINT = "配置改动后需重新确认；项目配置不能放宽审批策略。"
TRUSTED_WITH_CLI_HINT = (
    "配置改动后需重新确认；本次以命令行的 --approval 为准，项目配置里的审批策略不列入变化；"
    "不带 --approval 运行时，这一行仍不能放宽审批策略。"
)


def format_config_changes(
    changes: Sequence[ConfigChange], *, cli_overrides: Mapping[str, Any] | None
) -> list[str]:
    # Why: 命令行给了值时两次加载都带着它，表里只列这次运行真正生效的改动，基线也要写上它。
    baseline = BASELINE_WITH_CLI if cli_overrides else BASELINE
    if not changes:
        return [f"与{baseline}没有差异。"]
    lines = [f"相对{baseline}的变化（敏感值已脱敏）："]
    for change in changes:
        line = f"  {change.key}: {_format_value(change.before)} → {_format_value(change.after)}"
        if change.consequence:
            line = f"{line}（{change.consequence}）"
        lines.append(line)
    return lines


def format_trust_prompt(
    trust: ProjectTrust, changes: Sequence[ConfigChange], *, cli_overrides: Mapping[str, Any] | None
) -> str:
    lines = [
        "",
        "[项目配置] 发现项目级配置，加载前需要确认：",
        f"路径：{trust.path}",
        _format_status(trust),
        *format_config_changes(changes, cli_overrides=cli_overrides),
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
    cli_overrides: Mapping[str, Any] | None,
    read_line: Callable[[], str] | None = None,
    write: Callable[[str], object] | None = None,
) -> TrustChoice:
    reader = sys.stdin.readline if read_line is None else read_line
    writer = sys.stderr.write if write is None else write
    while True:
        writer(format_trust_prompt(trust, changes, cli_overrides=cli_overrides))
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
