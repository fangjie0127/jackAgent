from __future__ import annotations

import json
import re
import string
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal
from urllib.parse import urlsplit

from jackagent.security.paths import WorkspaceBoundary, WorkspaceBoundaryError
from jackagent.security.shell import (
    ShellThreat,
    rememberable_command,
    shell_threat,
    shell_tokens,
)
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


NOT_REMEMBERABLE_TOOLS = frozenset({"delete", "task"})
REMEMBER_PATH_ARGS: dict[str, str] = {
    "write_file": "file_path",
    "edit_file": "file_path",
    "office_create": "path",
}
SHELL_REMEMBER_DESCRIPTION = "记住这条命令（命令与 cwd 完全一致才免审）"
# Why: 只有 ASCII 的域名 / IP 字面量，各个客户端连到的才是同一个主机；带空白、控制字符、%
# 或非 ASCII 的主机会被客户端改写成别的主机或者直接拒绝，这样的范围记不住。
HOST_CHARS = frozenset(string.ascii_letters + string.digits + "-._:")


@dataclass(frozen=True)
class RememberScope:
    kind: Literal["path", "host", "tool", "command"]
    value: str
    description: str


def remember_scope(
    risk: RiskLevel,
    tool: str,
    args: Mapping[str, Any],
    boundary: WorkspaceBoundary | None,
) -> RememberScope | None:
    if risk is RiskLevel.READONLY or tool in NOT_REMEMBERABLE_TOOLS:
        return None
    if risk is RiskLevel.EXEC:
        return _exec_scope(tool, args, boundary)
    if tool == "web_fetch":
        return _host_scope(args)
    targets = _remember_targets(tool, args)
    if targets is None:
        # Why: 没有目标路径的 WRITE 按工具名记住，等于放行之后所有内容，一律不可记住。
        if risk is not RiskLevel.NETWORK:
            return None
        return RememberScope("tool", tool, f"仅此工具 {tool}")
    resolved = _resolve_targets(targets, boundary)
    if resolved is None:
        return None
    label = "仅此文件" if len(resolved) == 1 else "仅这些文件"
    return RememberScope("path", "|".join(resolved), f"{label} {'、'.join(resolved)}")


def _exec_scope(
    tool: str, args: Mapping[str, Any], boundary: WorkspaceBoundary | None
) -> RememberScope | None:
    if tool != "run_shell" or boundary is None:
        return None
    command = args.get("command")
    if not isinstance(command, str):
        return None
    tokens = shell_tokens(command)
    if tokens is None or not rememberable_command(command, tokens):
        return None
    try:
        cwd = boundary.resolve_cwd(args.get("cwd"))
    except WorkspaceBoundaryError:
        return None
    # Why: 同一条命令换个目录执行，删掉的可能是另一个文件，cwd 必须进入记住的范围。
    return RememberScope("command", f"{cwd.as_posix()}\n{command}", SHELL_REMEMBER_DESCRIPTION)


def _host_scope(args: Mapping[str, Any]) -> RememberScope | None:
    url = args.get("url")
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError:
        # Why: 畸形地址（括号不配对的 IPv6、端口里有空格）解析时报错；记不住它，审批照常提示。
        return None
    if not host or any(char not in HOST_CHARS for char in host):
        return None
    if port is None:
        return RememberScope("host", host.lower(), f"仅此域名 {host.lower()}")
    # Why: 同一域名不同端口是不同的服务，端口要进入记住的范围。
    scoped = f"{host.lower()}:{port}"
    return RememberScope("host", scoped, f"仅此域名和端口 {scoped}")


def _remember_targets(tool: str, args: Mapping[str, Any]) -> list[str] | None:
    if tool == "office_edit":
        raw = args.get("args")
        if not isinstance(raw, list) or not all(isinstance(item, str) and item for item in raw):
            return []
        return raw[:2] if args.get("command") == "merge" else raw[:1]
    arg_name = REMEMBER_PATH_ARGS.get(tool)
    if arg_name is None:
        return None
    raw = args.get(arg_name)
    return [raw] if isinstance(raw, str) and raw.strip() else []


def _resolve_targets(targets: list[str], boundary: WorkspaceBoundary | None) -> list[str] | None:
    if boundary is None or not targets:
        return None
    resolved: list[str] = []
    for target in targets:
        try:
            resolved.append(boundary.resolve(target).as_posix())
        except WorkspaceBoundaryError:
            return None
    return resolved


class RememberedApprovals:
    def __init__(self, boundary: WorkspaceBoundary | None = None) -> None:
        self._boundary = boundary
        self._keys: set[str] = set()

    def scope_for(
        self, risk: RiskLevel, tool: str, args: Mapping[str, Any]
    ) -> RememberScope | None:
        return remember_scope(risk, tool, args, self._boundary)

    def key_for(self, risk: RiskLevel, tool: str, args: Mapping[str, Any]) -> str | None:
        scope = self.scope_for(risk, tool, args)
        if scope is None:
            return None
        return f"{risk.value}:{tool}:{scope.value}"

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

    def rebind(self, boundary: WorkspaceBoundary | None) -> None:
        # 记住的范围是按旧 boundary 解析的，换了 boundary 就不再有效。
        self._boundary = boundary
        self._keys.clear()

    def snapshot(self) -> frozenset[str]:
        return frozenset(self._keys)


class ApprovalPolicyEngine:
    def __init__(
        self,
        policy: ApprovalPolicy,
        remembered: RememberedApprovals | None = None,
        boundary: WorkspaceBoundary | None = None,
    ) -> None:
        self._policy = policy
        self._boundary = boundary
        self._remembered = RememberedApprovals(boundary) if remembered is None else remembered

    @property
    def policy(self) -> ApprovalPolicy:
        return self._policy

    @property
    def remembered(self) -> RememberedApprovals:
        return self._remembered

    @property
    def boundary(self) -> WorkspaceBoundary | None:
        return self._boundary

    def rebind(self, boundary: WorkspaceBoundary) -> None:
        """切换会话后改用新的 WorkspaceBoundary；换范围后已记住的审批不再有效。"""
        self._boundary = boundary
        self._remembered.rebind(boundary)

    def dangerous_reason(self, risk: RiskLevel, tool: str, args: Mapping[str, Any]) -> str | None:
        if risk != RiskLevel.EXEC:
            return None
        command = args.get("command")
        if not isinstance(command, str):
            return None
        rule = match_dangerous_command(command)
        return None if rule is None else rule.reason

    def path_threat(self, tool: str, args: Mapping[str, Any]) -> ShellThreat:
        """auto 策略下 run_shell 不能直接放行的删除与写入；其余情况一律为空。"""
        if self._policy is not ApprovalPolicy.AUTO or self._boundary is None:
            return ShellThreat()
        if tool != "run_shell":
            return ShellThreat()
        command = args.get("command")
        cwd_arg = args.get("cwd")
        if not isinstance(command, str) or not (cwd_arg is None or isinstance(cwd_arg, str)):
            return ShellThreat()
        try:
            cwd = self._boundary.resolve_cwd(cwd_arg)
        except WorkspaceBoundaryError:
            return ShellThreat()
        return shell_threat(command, cwd=cwd, boundary=self._boundary)

    def _needs_path_approval(self, tool: str, args: Mapping[str, Any]) -> bool:
        threat = self.path_threat(tool, args)
        return bool(threat.outside or threat.undetermined)

    def action_for(self, risk: RiskLevel, tool: str, args: Mapping[str, Any]) -> ApprovalAction:
        base = POLICY_MATRIX[self._policy][risk]
        if base == ApprovalAction.ALLOW:
            if self._policy == ApprovalPolicy.AUTO:
                if self.dangerous_reason(risk, tool, args) is not None:
                    return ApprovalAction.DENY
                if self._needs_path_approval(tool, args):
                    return ApprovalAction.ASK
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
        if risk is RiskLevel.READONLY:
            return False
        if self.dangerous_reason(risk, tool, args) is not None:
            return False
        if self._needs_path_approval(tool, args):
            return False
        return self._remembered.scope_for(risk, tool, args) is not None

    def remember_scope(
        self,
        risk: RiskLevel,
        tool: str,
        args: Mapping[str, Any],
    ) -> RememberScope | None:
        if not self.can_remember(risk, tool, args):
            return None
        return self._remembered.scope_for(risk, tool, args)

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
    remember_scope: str | None = None
    outside_targets: tuple[str, ...] = ()
    # 有删除或写入、但目标所在目录判断不了的操作（命令片段与原因）。
    undetermined: tuple[str, ...] = ()


class ApprovalError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


class ApprovalUnavailableError(ApprovalError):
    def __init__(
        self, tool: str, outside_targets: Sequence[str] = (), undetermined: Sequence[str] = ()
    ) -> None:
        super().__init__(
            "approval_unavailable", _unavailable_message(tool, outside_targets, undetermined)
        )


def _unavailable_message(
    tool: str, outside_targets: Sequence[str], undetermined: Sequence[str]
) -> str:
    reasons = []
    if outside_targets:
        reasons.append(f"该命令要删除或覆盖工作区之外的路径（{'、'.join(outside_targets)}）")
    if undetermined:
        reasons.append(
            "命令里有删除或写文件的操作，但判断不了目标是不是在工作区之内"
            f"（{'；'.join(undetermined)}）"
        )
    if reasons:
        return (
            f"当前为非交互模式，无法确认工具 {tool} 的调用："
            f"{'；'.join(reasons)}，auto 策略下这类操作必须由用户确认。"
            "请在交互模式下运行，或把命令改为只操作工作区内的路径。"
        )
    return (
        f"当前为非交互模式，无法为工具 {tool} 请求审批："
        "非交互模式下 --approval ask 不能向用户请求审批，"
        "请改用 --approval readonly 或 --approval auto。"
    )


ApprovalCallback = Callable[[ApprovalRequest], ApprovalChoice]


def non_interactive_approval(request: ApprovalRequest) -> ApprovalChoice:
    raise ApprovalUnavailableError(request.tool, request.outside_targets, request.undetermined)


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


def describe_tool_call(
    tool: str, args: Mapping[str, Any], *, boundary: WorkspaceBoundary | None = None
) -> str:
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
        parts = [f"命令：{_short(args.get('command'))}"]
        if tool == "run_shell" and boundary is not None:
            parts.append(f"cwd：{_shell_cwd(args, boundary)}")
        return "；".join(parts)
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


def _shell_cwd(args: Mapping[str, Any], boundary: WorkspaceBoundary) -> str:
    try:
        return boundary.resolve_cwd(args.get("cwd")).as_posix()
    except WorkspaceBoundaryError:
        return _short(args.get("cwd"))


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
