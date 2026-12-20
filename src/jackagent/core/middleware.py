from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command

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
