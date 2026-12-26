from __future__ import annotations

import sys
from collections.abc import Callable

from jackagent.security.policy import (
    ApprovalCallback,
    ApprovalChoice,
    ApprovalRequest,
    non_interactive_approval,
)

DANGEROUS_WARNING = "警告：该调用命中高风险命令规则，本次不可记住。"
OUTSIDE_TARGETS_WARNING = "警告：该命令要删除或覆盖工作区之外的路径，需要你确认："
UNDETERMINED_WARNING = (
    "警告：该命令里有删除或写文件的操作，但判断不了目标是不是在工作区之内，需要你确认："
)
ANSI_RED = "\x1b[31m"
ANSI_RESET = "\x1b[0m"


def format_approval_prompt(request: ApprovalRequest) -> str:
    lines = [
        "",
        f"[审批] 工具：{request.tool}",
        f"风险等级：{request.risk.value}",
        f"摘要：{request.summary}",
    ]
    if request.agent is not None:
        lines.insert(2, f"子 Agent：{request.agent}")
    if request.dangerous:
        lines.append(f"{ANSI_RED}{DANGEROUS_WARNING}{ANSI_RESET}")
    if request.outside_targets:
        targets = "、".join(request.outside_targets)
        lines.append(f"{ANSI_RED}{OUTSIDE_TARGETS_WARNING}{targets}{ANSI_RESET}")
    if request.undetermined:
        reasons = "；".join(request.undetermined)
        lines.append(f"{ANSI_RED}{UNDETERMINED_WARNING}{reasons}{ANSI_RESET}")
    if request.can_remember:
        lines.append("请选择：[1] 允许  [2] 拒绝  [3] 允许并记住（本会话有效）")
        if request.remember_scope is not None:
            lines.append(f"记住：{request.remember_scope}")
    else:
        lines.append("请选择：[1] 允许  [2] 拒绝（本次不可记住）")
    lines.append("> ")
    return "\n".join(lines)


def parse_approval_choice(text: str, can_remember: bool) -> ApprovalChoice | None:
    normalized = text.strip().lower()
    if normalized in {"1", "y", "yes", "allow", "允许"}:
        return ApprovalChoice.ALLOW
    if normalized in {"2", "n", "no", "deny", "拒绝"}:
        return ApprovalChoice.DENY
    if can_remember and normalized in {"3", "remember", "记住", "允许并记住"}:
        return ApprovalChoice.REMEMBER
    return None


def interactive_approval(
    request: ApprovalRequest,
    *,
    read_line: Callable[[], str] | None = None,
    write: Callable[[str], object] | None = None,
) -> ApprovalChoice:
    reader = sys.stdin.readline if read_line is None else read_line
    writer = sys.stderr.write if write is None else write
    while True:
        writer(format_approval_prompt(request))
        line = reader()
        if line == "":
            return ApprovalChoice.DENY
        choice = parse_approval_choice(line, request.can_remember)
        if choice is not None:
            return choice
        hint = (
            "输入无效，请输入 1、2 或 3。" if request.can_remember else "输入无效，请输入 1 或 2。"
        )
        writer(hint + "\n")


def make_approval_callback() -> ApprovalCallback:
    if not sys.stdin.isatty():
        return non_interactive_approval
    return interactive_approval
