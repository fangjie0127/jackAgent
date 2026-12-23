from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Literal

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import StructuredTool

from jackagent.config import AgentConfig, Config, MemoryConfig
from jackagent.core.runner import SessionRuntime
from jackagent.core.session import (
    ApprovalRecord,
    AssistantMessageRecord,
    Session,
    SessionStore,
    ToolCallRecord,
    ToolResultRecord,
    UserMessageRecord,
)
from jackagent.mcp import McpToolSpec
from jackagent.security.policy import (
    ApprovalChoice,
    ApprovalRequest,
)
from jackagent.tools.ask_user import non_interactive_ask
from jackagent.tools.registry import RiskLevel, ToolMeta
from tests.unit.fakes import ScriptedChatModel

MEMORY_OFF = MemoryConfig(auto_recall=False, auto_retain=False)


class FakeMcpProvider:
    def __init__(self, specs: Sequence[McpToolSpec]) -> None:
        self._specs = list(specs)
        self.load_calls = 0
        self.closed = False

    def load_tools(self) -> list[McpToolSpec]:
        self.load_calls += 1
        return list(self._specs)

    def close(self) -> None:
        self.closed = True


def _mcp_spec(
    name: str,
    risk: RiskLevel,
    calls: list[dict[str, Any]],
    fields: Sequence[str] = ("text",),
) -> McpToolSpec:
    def run(**kwargs: Any) -> str:
        calls.append(kwargs)
        return f"mcp:{name}"

    description = "测试 MCP 工具"
    schema = {
        "type": "object",
        "properties": {field: {"type": "string"} for field in fields},
        "required": list(fields),
    }
    tool = StructuredTool.from_function(
        func=run,
        name=name,
        description=description,
        args_schema=schema,
    )
    meta = ToolMeta(name=name, group="mcp", risk=risk, description=description)
    return McpToolSpec(meta=meta, server="fake", original_name=name, tool=tool)


def _tool_call(name: str, args: dict[str, Any], call_id: str = "c1") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": name,
                "args": args,
                "id": call_id,
                "type": "tool_call",
            }
        ],
    )


def _runtime(
    workdir: Path,
    script: Sequence[AIMessage],
    *,
    approval: Literal["auto", "ask", "readonly"] = "ask",
    provider: FakeMcpProvider | None = None,
    approve: Callable[[ApprovalRequest], ApprovalChoice] | None = None,
) -> tuple[SessionRuntime, Session, ScriptedChatModel, list[ApprovalRequest]]:
    fake = ScriptedChatModel(script=list(script))
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    asked: list[ApprovalRequest] = []

    def default_approve(request: ApprovalRequest) -> ApprovalChoice:
        asked.append(request)
        return ApprovalChoice.ALLOW

    runtime = SessionRuntime(
        config=Config(agent=AgentConfig(approval=approval), memory=MEMORY_OFF),
        session=session,
        model_name="m",
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=None,
        approve=default_approve if approve is None else approve,
        mcp=provider,
    )
    return runtime, session, fake, asked


def test_ask_policy_interrupts_write_mcp_tool_and_records_approval(workdir: Path) -> None:
    calls: list[dict[str, Any]] = []
    spec = _mcp_spec("mcp__fake__write", RiskLevel.WRITE, calls)
    provider = FakeMcpProvider([spec])
    runtime, session, fake, asked = _runtime(
        workdir,
        [_tool_call("mcp__fake__write", {"text": "你好"}), AIMessage(content="已完成")],
        approval="ask",
        provider=provider,
    )

    events = list(runtime.run_turn("调用 MCP 写入工具"))

    approval_events = [event for event in events if event.type == "approval_required"]
    assert len(approval_events) == 1
    assert approval_events[0].tool == "mcp__fake__write"
    assert approval_events[0].risk == "write"
    assert len(asked) == 1
    assert asked[0].tool == "mcp__fake__write"
    assert asked[0].risk is RiskLevel.WRITE
    assert calls == [{"text": "你好"}]
    assert "mcp__fake__write" in fake.bound_tool_names[-1]

    records = session.records
    assert [type(record) for record in records] == [
        UserMessageRecord,
        ToolCallRecord,
        ApprovalRecord,
        ToolResultRecord,
        AssistantMessageRecord,
    ]
    approval = records[2]
    assert isinstance(approval, ApprovalRecord)
    assert approval.decision == "allow"
    result = records[3]
    assert isinstance(result, ToolResultRecord)
    assert result.ok is True
    assert result.content == "mcp:mcp__fake__write"
    end_event = next(event for event in events if event.type == "tool_call_end")
    assert end_event.ok is True
    runtime.close()
    assert provider.closed is True


def test_readonly_policy_hides_write_mcp_tool_and_keeps_readonly(workdir: Path) -> None:
    calls: list[dict[str, Any]] = []
    provider = FakeMcpProvider(
        [
            _mcp_spec("mcp__fake__write", RiskLevel.WRITE, calls),
            _mcp_spec("mcp__fake__read", RiskLevel.READONLY, calls),
        ]
    )

    def fail_approval(request: ApprovalRequest) -> ApprovalChoice:
        raise AssertionError(f"readonly 不应请求审批：{request.tool}")

    runtime, _session, fake, _asked = _runtime(
        workdir,
        [AIMessage(content="只读回答")],
        approval="readonly",
        provider=provider,
        approve=fail_approval,
    )

    events = list(runtime.run_turn("你好"))

    bound = set(fake.bound_tool_names[-1])
    assert "mcp__fake__read" in bound
    assert "mcp__fake__write" not in bound
    assert calls == []
    assert all(event.type != "approval_required" for event in events)
    runtime.close()


def test_auto_policy_runs_write_mcp_tool_without_approval(workdir: Path) -> None:
    calls: list[dict[str, Any]] = []
    provider = FakeMcpProvider(
        [_mcp_spec("mcp__fake__exec", RiskLevel.EXEC, calls, fields=("command",))]
    )

    def fail_approval(request: ApprovalRequest) -> ApprovalChoice:
        raise AssertionError(f"auto 不应请求审批：{request.tool}")

    runtime, session, _fake, _asked = _runtime(
        workdir,
        [_tool_call("mcp__fake__exec", {"command": "run"}), AIMessage(content="已完成")],
        approval="auto",
        provider=provider,
        approve=fail_approval,
    )

    events = list(runtime.run_turn("执行 MCP 工具"))

    assert calls == [{"command": "run"}]
    assert all(event.type != "approval_required" for event in events)
    assert not any(isinstance(record, ApprovalRecord) for record in session.records)
    runtime.close()


def test_unavailable_default_mcp_server_warns_and_turn_still_succeeds(
    workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (workdir / "README.md").write_text("hello mcp\n", encoding="utf-8")
    config = Config.model_validate(
        {
            "agent": {"approval": "ask"},
            "memory": {"auto_recall": False, "auto_retain": False},
            "mcp": {
                "servers": {
                    "bad": {
                        "command": "/nonexistent/mcp-binary-for-test",
                        "timeout_s": 3.0,
                    }
                }
            },
        }
    )
    fake = ScriptedChatModel(
        script=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "read_file",
                        "args": {"file_path": "README.md"},
                        "id": "call_1",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content="总结：hello mcp"),
        ]
    )
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    runtime = SessionRuntime(
        config=config,
        session=session,
        model_name="m",
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=None,
    )
    try:
        events = list(runtime.run_turn("读一下 README"))

        assert events[-1].type == "turn_end"
        end_event = next(event for event in events if event.type == "tool_call_end")
        assert end_event.ok is True
        assert "hello mcp" in (end_event.text or "")
        captured = capsys.readouterr()
        assert "警告：MCP server bad 不可用" in captured.err
        assert "已跳过该 server，其余能力不受影响。" in captured.err
        assert not any(name.startswith("mcp__") for name in fake.bound_tool_names[-1])
    finally:
        runtime.close()


def test_switch_session_to_new_workspace_recreates_mcp_provider(
    workdir: Path, tmp_path: Path
) -> None:
    calls: list[dict[str, Any]] = []
    provider = FakeMcpProvider([_mcp_spec("mcp__fake__write", RiskLevel.WRITE, calls)])
    runtime, _session, fake, _asked = _runtime(
        workdir,
        [AIMessage(content="回答")],
        provider=provider,
    )
    assert provider.load_calls == 1

    other = tmp_path / "other"
    other.mkdir()
    other_session = SessionStore().create(cwd=other, workspace_extra_dirs=[], model="m")
    runtime.switch_session(other_session)

    assert provider.closed is True
    list(runtime.run_turn("你好"))
    bound = set(fake.bound_tool_names[-1])
    assert not any(name.startswith("mcp__") for name in bound)
    runtime.close()
