from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest
from langchain_core.messages import ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest

from jackagent.core.middleware import PolicyGuardMiddleware, WorkspaceGuardMiddleware
from jackagent.security.paths import WorkspaceBoundary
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


@pytest.mark.parametrize(
    "policy",
    [ApprovalPolicy.AUTO, ApprovalPolicy.ASK, ApprovalPolicy.READONLY],
)
def test_guard_denies_unregistered_tool_even_when_auto(policy: ApprovalPolicy) -> None:
    engine = ApprovalPolicyEngine(policy)
    middleware = PolicyGuardMiddleware(_registry(), engine)
    called: list[ToolCallRequest] = []

    def handler(request: ToolCallRequest) -> ToolMessage:
        called.append(request)
        return ToolMessage(content="executed", name="shell_exec", tool_call_id="call_1")

    result = middleware.wrap_tool_call(_request("shell_exec", {"command": "ls"}), handler)

    assert called == []
    assert isinstance(result, ToolMessage)
    assert result.status == "error"
    payload = json.loads(str(result.content))
    assert payload["ok"] is False
    assert payload["reason"] == "未注册的工具：shell_exec"


def test_workspace_guard_resolves_shell_cwd_and_rejects_outside(
    tmp_path: Path, workdir: Path
) -> None:
    sub = workdir / "sub"
    sub.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    boundary = WorkspaceBoundary.from_paths(workdir)
    middleware = WorkspaceGuardMiddleware(boundary)
    captured: list[ToolCallRequest] = []

    def handler(request: ToolCallRequest) -> ToolMessage:
        captured.append(request)
        return ToolMessage(content="ok", name="run_shell", tool_call_id="call_1")

    result = middleware.wrap_tool_call(
        _request("run_shell", {"command": "pwd", "cwd": "sub"}),
        handler,
    )
    assert isinstance(result, ToolMessage)
    assert result.content == "ok"
    assert len(captured) == 1
    captured_args = captured[0].tool_call["args"]
    assert captured_args["cwd"] == str(sub.resolve())

    rejected = middleware.wrap_tool_call(
        _request("run_shell", {"command": "pwd", "cwd": str(outside)}),
        handler,
    )
    assert isinstance(rejected, ToolMessage)
    assert rejected.status == "error"
    payload = json.loads(str(rejected.content))
    assert payload["ok"] is False
    assert "路径越界" in payload["reason"]
    assert payload["allowed_dirs"] == [str(workdir.resolve())]
    assert len(captured) == 1
