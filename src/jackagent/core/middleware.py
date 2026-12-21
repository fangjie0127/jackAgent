from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import SystemMessage, ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command

from jackagent.security.paths import (
    FS_PATH_ARGS,
    WorkspaceBoundary,
    WorkspaceBoundaryError,
)
from jackagent.security.policy import ApprovalAction, ApprovalPolicyEngine
from jackagent.tools.registry import ToolRegistry


class PolicyGuardMiddleware(AgentMiddleware):
    def __init__(self, registry: ToolRegistry, engine: ApprovalPolicyEngine) -> None:
        self._registry = registry
        self._engine = engine

    def wrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
    ) -> ToolMessage | Command[Any]:
        call = request.tool_call
        raw_name = call.get("name")
        tool = raw_name if isinstance(raw_name, str) else ""
        raw_args = call.get("args")
        args: dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}
        if self._registry.meta(tool) is None:
            content = json.dumps(
                {"ok": False, "error": "工具调用被拒绝", "reason": f"未注册的工具：{tool}"},
                ensure_ascii=False,
            )
            return ToolMessage(
                content=content,
                name=tool,
                tool_call_id=str(call.get("id") or ""),
                status="error",
            )
        risk = self._registry.risk(tool)
        if self._engine.action_for(risk, tool, args) is ApprovalAction.DENY:
            reason = self._engine.dangerous_reason(risk, tool, args) or "当前审批策略禁止该工具调用"
            content = json.dumps(
                {"ok": False, "error": "工具调用被拒绝", "reason": reason},
                ensure_ascii=False,
            )
            return ToolMessage(
                content=content,
                name=tool,
                tool_call_id=str(call.get("id") or ""),
                status="error",
            )
        return handler(request)


class WorkspaceGuardMiddleware(AgentMiddleware):
    def __init__(self, boundary: WorkspaceBoundary) -> None:
        self._boundary = boundary

    def wrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
    ) -> ToolMessage | Command[Any]:
        call = request.tool_call
        raw_name = call.get("name")
        tool = raw_name if isinstance(raw_name, str) else ""
        is_shell = tool == "run_shell"
        arg_name = "cwd" if is_shell else FS_PATH_ARGS.get(tool)
        if arg_name is None:
            return handler(request)
        raw_args = call.get("args")
        args: dict[str, Any] = dict(raw_args) if isinstance(raw_args, dict) else {}
        try:
            if is_shell:
                resolved = self._boundary.resolve_cwd(args.get("cwd"))
            else:
                resolved = self._boundary.resolve_tool_path(tool, args.get(arg_name))
        except WorkspaceBoundaryError as exc:
            return self._reject(tool, call, exc)
        args[arg_name] = str(resolved)
        return handler(request.override(tool_call={**call, "args": args}))

    def _reject(
        self,
        tool: str,
        call: Mapping[str, Any],
        exc: WorkspaceBoundaryError,
    ) -> ToolMessage:
        content = json.dumps(
            {
                "ok": False,
                "error": "工具调用被拒绝",
                "reason": str(exc),
                "allowed_dirs": list(self._boundary.allowed_dirs),
            },
            ensure_ascii=False,
        )
        return ToolMessage(
            content=content,
            name=tool,
            tool_call_id=str(call.get("id") or ""),
            status="error",
        )


class ToolVisibilityMiddleware(AgentMiddleware):
    def __init__(self, hidden_tools: frozenset[str]) -> None:
        self._hidden_tools = hidden_tools

    def wrap_model_call(
        self,
        request: Any,
        handler: Callable[[Any], Any],
    ) -> Any:
        if not self._hidden_tools:
            return handler(request)
        filtered = [tool for tool in request.tools if _tool_name(tool) not in self._hidden_tools]
        return handler(request.override(tools=filtered))

    def wrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
    ) -> ToolMessage | Command[Any]:
        raw_name = request.tool_call.get("name")
        if isinstance(raw_name, str) and raw_name in self._hidden_tools:
            return ToolMessage(
                content=f"Error: {raw_name} is not available.",
                name=raw_name,
                tool_call_id=str(request.tool_call.get("id") or ""),
                status="error",
            )
        return handler(request)


def _tool_name(tool: Any) -> str | None:
    if isinstance(tool, dict):
        name = tool.get("name")
        return name if isinstance(name, str) else None
    name = getattr(tool, "name", None)
    return name if isinstance(name, str) else None


class SystemTextNormalizeMiddleware(AgentMiddleware):
    def wrap_model_call(
        self,
        request: Any,
        handler: Callable[[Any], Any],
    ) -> Any:
        system_message = request.system_message
        if isinstance(system_message, SystemMessage):
            normalized = _normalize_system_content(system_message.content)
            if normalized is not None:
                request = request.override(system_message=SystemMessage(content=normalized))
        return handler(request)


def _normalize_system_content(content: Any) -> str | None:
    if not isinstance(content, list) or not content:
        return None
    parts: list[str] = []
    for block in content:
        if isinstance(block, str):
            parts.append(block)
            continue
        if isinstance(block, Mapping) and block.get("type") == "text":
            text = block.get("text")
            if isinstance(text, str):
                parts.append(text)
                continue
        return None
    return "".join(parts)
