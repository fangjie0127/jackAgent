from __future__ import annotations

import json
from typing import Any, cast

from langchain_core.messages import ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest

from jackagent.core.middleware import PolicyGuardMiddleware
from jackagent.security.policy import ApprovalPolicy, ApprovalPolicyEngine
from jackagent.tools.registry import RiskLevel, ToolEntry, ToolMeta, ToolRegistry


def _registry() -> ToolRegistry:
    return ToolRegistry(
        [
            ToolEntry(ToolMeta("run_shell", "shell", RiskLevel.EXEC, "执行命令"), True),
            ToolEntry(ToolMeta("read_file", "fs", RiskLevel.READONLY, "读取文件"), True),
        ]
    )


def _request(tool: str, args: dict[str, Any]) -> ToolCallRequest:
    return ToolCallRequest(
        tool_call={"name": tool, "args": args, "id": "call_1", "type": "tool_call"},
        tool=None,
        state={},
        runtime=cast(Any, None),
    )


def test_guard_denies_dangerous_exec_in_auto_without_calling_handler() -> None:
    engine = ApprovalPolicyEngine(ApprovalPolicy.AUTO)
    middleware = PolicyGuardMiddleware(_registry(), engine)
    called: list[ToolCallRequest] = []

    def handler(request: ToolCallRequest) -> ToolMessage:
        called.append(request)
        return ToolMessage(content="executed", name="run_shell", tool_call_id="call_1")

    result = middleware.wrap_tool_call(_request("run_shell", {"command": "sudo rm -rf /"}), handler)
    assert called == []
    assert isinstance(result, ToolMessage)
    assert result.status == "error"
    assert result.tool_call_id == "call_1"
    payload = json.loads(str(result.content))
    assert payload["ok"] is False
    assert payload["reason"]


def test_guard_allows_normal_call_to_reach_handler() -> None:
    engine = ApprovalPolicyEngine(ApprovalPolicy.AUTO)
    middleware = PolicyGuardMiddleware(_registry(), engine)
    called: list[ToolCallRequest] = []

    def handler(request: ToolCallRequest) -> ToolMessage:
        called.append(request)
        return ToolMessage(content="ok", name="run_shell", tool_call_id="call_1")

    result = middleware.wrap_tool_call(_request("run_shell", {"command": "ls -la"}), handler)
    assert len(called) == 1
    assert isinstance(result, ToolMessage)
    assert result.content == "ok"
