from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from jackagent.tools.registry import RiskLevel


class ApprovalPolicy(StrEnum):
    AUTO = "auto"
    ASK = "ask"
    READONLY = "readonly"


class ApprovalAction(StrEnum):
    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


class ApprovalChoice(StrEnum):
    ALLOW = "allow"
    DENY = "deny"
    REMEMBER = "remember"


POLICY_MATRIX: dict[ApprovalPolicy, dict[RiskLevel, ApprovalAction]] = {
    ApprovalPolicy.AUTO: {
        RiskLevel.READONLY: ApprovalAction.ALLOW,
        RiskLevel.WRITE: ApprovalAction.ALLOW,
        RiskLevel.EXEC: ApprovalAction.ALLOW,
        RiskLevel.NETWORK: ApprovalAction.ALLOW,
    },
    ApprovalPolicy.ASK: {
        RiskLevel.READONLY: ApprovalAction.ALLOW,
        RiskLevel.WRITE: ApprovalAction.ASK,
        RiskLevel.EXEC: ApprovalAction.ASK,
        RiskLevel.NETWORK: ApprovalAction.ASK,
    },
    ApprovalPolicy.READONLY: {
        RiskLevel.READONLY: ApprovalAction.ALLOW,
        RiskLevel.WRITE: ApprovalAction.DENY,
        RiskLevel.EXEC: ApprovalAction.DENY,
        RiskLevel.NETWORK: ApprovalAction.DENY,
    },
}

MAX_CONSECUTIVE_REJECTIONS = 3
REJECTION_STOP_MESSAGE = "已连续拒绝 3 次工具调用，已自动停止。请告诉我下一步如何处理。"
OFFICE_EDIT_ARGS_SUMMARY_LIMIT = 200


@dataclass(frozen=True)
class DangerousRule:
    name: str
    pattern: re.Pattern[str]
    reason: str


_DANGEROUS_RULE_DEFS: tuple[tuple[str, str, str], ...] = (
    (
        "rm_root",
        r"\brm\s+(?:-\S+\s+)*(?:--no-preserve-root\s+)*(?:/|~|\$HOME|\$\{HOME\}|root)(?:/|\s|\*|$)",
        "递归删除根目录或用户主目录",
    ),
    ("sudo", r"\bsudo\b", "提权执行命令"),
    ("mkfs", r"\bmkfs(?:\.\w+)?\b", "格式化文件系统"),
    ("dd_device", r"\bdd\b[^\n]*\bof=/dev/", "直接写入块设备"),
    (
        "pipe_shell",
        r"\b(?:curl|wget)\b[^\n|]*\|\s*(?:sudo\s+)?(?:ba|z|da|k)?sh\b",
        "下载内容并直接交给 Shell 执行",
    ),
    ("chmod_root", r"\bchmod\s+(?:-\S+\s+)*777\s+/(?:\s|$|\*)", "把根目录权限改为所有人可写"),
    ("fork_bomb", r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:", "Fork 炸弹"),
    ("shutdown", r"\b(?:shutdown|reboot|halt|poweroff)\b", "关机或重启系统"),
)

DANGEROUS_RULES: tuple[DangerousRule, ...] = tuple(
    DangerousRule(name=name, pattern=re.compile(pattern, re.IGNORECASE), reason=reason)
    for name, pattern, reason in _DANGEROUS_RULE_DEFS
)


def match_dangerous_command(command: str) -> DangerousRule | None:
    for rule in DANGEROUS_RULES:
        if rule.pattern.search(command):
            return rule
    return None


def remember_token(risk: RiskLevel, tool: str, args: Mapping[str, Any]) -> str | None:
    if risk == RiskLevel.READONLY:
        return None
    if risk == RiskLevel.EXEC:
        command = args.get("command")
        if not isinstance(command, str):
            return None
        tokens = command.split()
        return tokens[0] if tokens else None
    if risk in {RiskLevel.WRITE, RiskLevel.NETWORK}:
        return tool or None
    return None


class RememberedApprovals:
    def __init__(self) -> None:
        self._keys: set[str] = set()

    def key_for(self, risk: RiskLevel, tool: str, args: Mapping[str, Any]) -> str | None:
        token = remember_token(risk, tool, args)
        if token is None:
            return None
        return f"{risk.value}:{token}"

    def remember(self, risk: RiskLevel, tool: str, args: Mapping[str, Any]) -> bool:
        if _is_dangerous_exec(risk, args):
            return False
        key = self.key_for(risk, tool, args)
        if key is None:
            return False
        self._keys.add(key)
        return True

    def is_remembered(self, risk: RiskLevel, tool: str, args: Mapping[str, Any]) -> bool:
        key = self.key_for(risk, tool, args)
        return key is not None and key in self._keys

    def clear(self) -> None:
        self._keys.clear()

    def snapshot(self) -> frozenset[str]:
        return frozenset(self._keys)


class ApprovalPolicyEngine:
    def __init__(
        self,
        policy: ApprovalPolicy,
        remembered: RememberedApprovals | None = None,
    ) -> None:
        self._policy = policy
        self._remembered = RememberedApprovals() if remembered is None else remembered

    @property
    def policy(self) -> ApprovalPolicy:
        return self._policy

    @property
    def remembered(self) -> RememberedApprovals:
        return self._remembered

    def dangerous_reason(self, risk: RiskLevel, tool: str, args: Mapping[str, Any]) -> str | None:
        if risk != RiskLevel.EXEC:
            return None
        command = args.get("command")
        if not isinstance(command, str):
            return None
        rule = match_dangerous_command(command)
        return None if rule is None else rule.reason

    def action_for(self, risk: RiskLevel, tool: str, args: Mapping[str, Any]) -> ApprovalAction:
        base = POLICY_MATRIX[self._policy][risk]
        if base == ApprovalAction.ALLOW:
            if (
                self._policy == ApprovalPolicy.AUTO
                and self.dangerous_reason(risk, tool, args) is not None
            ):
                return ApprovalAction.DENY
            return ApprovalAction.ALLOW
        if base == ApprovalAction.DENY:
            return ApprovalAction.DENY
        if self.dangerous_reason(risk, tool, args) is not None:
            return ApprovalAction.ASK
        if self._remembered.is_remembered(risk, tool, args):
            return ApprovalAction.ALLOW
        return ApprovalAction.ASK

    def requires_interrupt(self, risk: RiskLevel, tool: str, args: Mapping[str, Any]) -> bool:
        return self.action_for(risk, tool, args) == ApprovalAction.ASK

    def can_remember(self, risk: RiskLevel, tool: str, args: Mapping[str, Any]) -> bool:
        if risk == RiskLevel.READONLY:
            return False
        if self.dangerous_reason(risk, tool, args) is not None:
            return False
        return remember_token(risk, tool, args) is not None

    def remember(self, risk: RiskLevel, tool: str, args: Mapping[str, Any]) -> bool:
        if not self.can_remember(risk, tool, args):
            return False
        return self._remembered.remember(risk, tool, args)


@dataclass(frozen=True)
class ApprovalRequest:
    call_id: str
    tool: str
    risk: RiskLevel
    args: Mapping[str, Any]
    summary: str
    dangerous: bool
    can_remember: bool
    agent: str | None = None


class ApprovalError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


class ApprovalUnavailableError(ApprovalError):
    def __init__(self, tool: str) -> None:
        super().__init__(
            "approval_unavailable",
            f"当前为非交互模式，无法为工具 {tool} 请求审批："
            "非交互模式下 --approval ask 不能向用户请求审批，"
            "请改用 --approval readonly 或 --approval auto。",
        )


ApprovalCallback = Callable[[ApprovalRequest], ApprovalChoice]


def non_interactive_approval(request: ApprovalRequest) -> ApprovalChoice:
    raise ApprovalUnavailableError(request.tool)


def rejection_message(tool: str) -> str:
    return json.dumps(
        {
            "ok": False,
            "error": "用户拒绝了该工具调用",
            "tool": tool,
            "hint": "不要重试该工具调用，除非用户明确要求。",
        },
        ensure_ascii=False,
    )


def describe_tool_call(tool: str, args: Mapping[str, Any]) -> str:
    if tool == "hindsight_retain":
        return _describe_retain(args)
    if tool == "office_create":
        return f"路径：{_short(args.get('path'))}"
    if tool == "office_edit":
        return _describe_office_edit(args)
    if tool == "web_search":
        return f"搜索：{_short(args.get('query'))}"
    if tool == "web_fetch":
        return f"抓取：{_short(args.get('url'))}"
    if "command" in args:
        return f"命令：{_short(args.get('command'))}"
    path = args.get("file_path") or args.get("path")
    if isinstance(path, str) and any(
        key in args for key in ("content", "old_string", "new_string", "old", "new")
    ):
        parts = [f"路径：{path}"]
        for key, label in (
            ("content", "内容"),
            ("old_string", "原内容"),
            ("new_string", "新内容"),
            ("old", "原内容"),
            ("new", "新内容"),
        ):
            if key in args:
                parts.append(f"{label}：{_short(args[key])}")
        return "；".join(parts)
    return json.dumps(dict(args), ensure_ascii=False, sort_keys=True)


def _describe_retain(args: Mapping[str, Any]) -> str:
    parts = [f"待写入内容：{_short(args.get('content'))}"]
    context = args.get("context")
    if isinstance(context, str) and context:
        parts.append(f"上下文：{context}")
    tags = args.get("tags")
    if isinstance(tags, list) and tags:
        parts.append("标签：" + "、".join(str(tag) for tag in tags))
    return "；".join(parts)


def _describe_office_edit(args: Mapping[str, Any]) -> str:
    command = args.get("command")
    raw_args = args.get("args")
    args_text = _short(raw_args, limit=OFFICE_EDIT_ARGS_SUMMARY_LIMIT)
    return f"命令：{_short(command)}；参数：{args_text}"


def _short(value: Any, limit: int | None = None) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    if limit is None or len(text) <= limit:
        return text
    return text[:limit] + "…"


def _is_dangerous_exec(risk: RiskLevel, args: Mapping[str, Any]) -> bool:
    if risk != RiskLevel.EXEC:
        return False
    command = args.get("command")
    if not isinstance(command, str):
        return False
    return match_dangerous_command(command) is not None
