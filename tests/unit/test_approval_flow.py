from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Literal

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from jackagent.config import AgentConfig, Config, MemoryConfig
from jackagent.core.events import Event
from jackagent.core.memory import MemoryService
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
from jackagent.security.policy import (
    REJECTION_STOP_MESSAGE,
    ApprovalChoice,
    ApprovalError,
    ApprovalRequest,
    non_interactive_approval,
)
from jackagent.tools.ask_user import non_interactive_ask
from tests.unit.fakes import FakeHindsightClient, ScriptedChatModel

MEMORY_OFF = MemoryConfig(auto_recall=False, auto_retain=False)


def _retain_call(call_id: str, content: str = "用户偏好 uv") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "hindsight_retain",
                "args": {"content": content},
                "id": call_id,
                "type": "tool_call",
            }
        ],
    )


def _write_call(call_id: str, content: str = "用户偏好 uv", file: str = "notes.md") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "write_file",
                "args": {"file_path": file, "content": content},
                "id": call_id,
                "type": "tool_call",
            }
        ],
    )


def _config(approval: Literal["auto", "ask", "readonly"] = "ask") -> Config:
    return Config(agent=AgentConfig(approval=approval), memory=MEMORY_OFF)


def _runtime(
    workdir: Path,
    script: Sequence[AIMessage],
    choices: Sequence[ApprovalChoice] = (),
    *,
    approval: Literal["auto", "ask", "readonly"] = "ask",
    approve: Callable[[ApprovalRequest], ApprovalChoice] | None = None,
    client: FakeHindsightClient | None = None,
) -> tuple[SessionRuntime, Session, ScriptedChatModel, FakeHindsightClient, list[ApprovalRequest]]:
    fake_client = FakeHindsightClient() if client is None else client
    service = MemoryService(MEMORY_OFF, workdir, client=fake_client, warn=lambda _: None)
    fake = ScriptedChatModel(script=list(script))
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    asked: list[ApprovalRequest] = []
    remaining = iter(choices)

    def default_approve(request: ApprovalRequest) -> ApprovalChoice:
        asked.append(request)
        return next(remaining)

    runtime = SessionRuntime(
        config=_config(approval),
        session=session,
        model_name="m",
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=service,
        approve=default_approve if approve is None else approve,
    )
    return runtime, session, fake, fake_client, asked


def test_ask_allow_runs_write_tool_and_records_approval(workdir: Path) -> None:
    runtime, session, fake, client, asked = _runtime(
        workdir,
        [_retain_call("c1"), AIMessage(content="已写入")],
        [ApprovalChoice.ALLOW],
    )

    events = list(runtime.run_turn("记住我偏好 uv"))

    assert [event.type for event in events if event.type == "approval_required"] == [
        "approval_required"
    ]
    approval_event = next(event for event in events if event.type == "approval_required")
    assert approval_event.call_id == "c1"
    assert approval_event.tool == "hindsight_retain"
    assert approval_event.risk == "write"
    assert "待写入内容：用户偏好 uv" in (approval_event.message or "")

    start_event = next(event for event in events if event.type == "tool_call_start")
    assert start_event.risk == "write"
    end_event = next(event for event in events if event.type == "tool_call_end")
    assert end_event.ok is True
    deltas = "".join(event.text or "" for event in events if event.type == "text_delta")
    assert deltas == "已写入"
    assert events[-1].type == "turn_end"

    assert len(asked) == 1
    assert asked[0].tool == "hindsight_retain"
    assert asked[0].risk.value == "write"
    assert "待写入内容：用户偏好 uv" in asked[0].summary
    assert asked[0].can_remember is False
    assert asked[0].remember_scope is None
    assert asked[0].dangerous is False
    assert client.stored == ["用户偏好 uv"]
    assert "hindsight_retain" in fake.bound_tool_names[-1]

    records = session.records
    assert [type(record) for record in records] == [
        UserMessageRecord,
        ToolCallRecord,
        ApprovalRecord,
        ToolResultRecord,
        AssistantMessageRecord,
    ]
    assert isinstance(records[1], ToolCallRecord)
    assert records[1].risk == "write"
    approval = records[2]
    assert isinstance(approval, ApprovalRecord)
    assert approval.call_id == "c1"
    assert approval.decision == "allow"
    result = records[3]
    assert isinstance(result, ToolResultRecord)
    assert result.ok is True
    assert "operation_id" in result.content
    assistant = records[4]
    assert isinstance(assistant, AssistantMessageRecord)
    assert assistant.content == "已写入"

    fake.script.append(AIMessage(content="第二轮回答"))
    list(runtime.run_turn("再问一次"))
    second_call = fake.seen_messages[-1]
    assert [type(message).__name__ for message in second_call] == [
        "SystemMessage",
        "HumanMessage",
        "AIMessage",
        "ToolMessage",
        "AIMessage",
        "HumanMessage",
    ]
    assert "已写入" in str(second_call[4].content)


def test_ask_deny_returns_structured_error_and_model_continues(workdir: Path) -> None:
    runtime, session, fake, client, _ = _runtime(
        workdir,
        [_retain_call("c1"), AIMessage(content="已放弃写入")],
        [ApprovalChoice.DENY],
    )

    events = list(runtime.run_turn("记住我偏好 uv"))

    end_event = next(event for event in events if event.type == "tool_call_end")
    assert end_event.ok is False
    deltas = "".join(event.text or "" for event in events if event.type == "text_delta")
    assert deltas == "已放弃写入"
    assert events[-1].type == "turn_end"
    assert client.stored == []

    second_call = fake.seen_messages[1]
    tool_messages = [message for message in second_call if isinstance(message, ToolMessage)]
    assert len(tool_messages) == 1
    assert tool_messages[0].tool_call_id == "c1"
    assert tool_messages[0].status == "error"
    content = str(tool_messages[0].content)
    assert "用户拒绝了该工具调用" in content
    assert '"ok": false' in content

    records = session.records
    approval = next(record for record in records if isinstance(record, ApprovalRecord))
    assert approval.decision == "deny"
    tool_result = next(record for record in records if isinstance(record, ToolResultRecord))
    assert tool_result.ok is False
    assert "用户拒绝了该工具调用" in tool_result.content


def test_write_tool_without_target_path_cannot_be_remembered(workdir: Path) -> None:
    runtime, session, _fake, client, asked = _runtime(
        workdir,
        [_retain_call("c1", "a"), _retain_call("c2", "b"), AIMessage(content="完成")],
        [ApprovalChoice.REMEMBER, ApprovalChoice.REMEMBER],
    )

    events = list(runtime.run_turn("记住两个偏好"))

    assert len(asked) == 2
    assert client.stored == ["a", "b"]
    assert [event.type for event in events].count("approval_required") == 2
    approvals = [record for record in session.records if isinstance(record, ApprovalRecord)]
    assert [(record.call_id, record.decision) for record in approvals] == [
        ("c1", "allow"),
        ("c2", "allow"),
    ]


def test_ask_remember_suppresses_second_interrupt_in_same_turn(workdir: Path) -> None:
    runtime, session, _fake, _client, asked = _runtime(
        workdir,
        [_write_call("c1", "a"), _write_call("c2", "b"), AIMessage(content="完成")],
        [ApprovalChoice.REMEMBER],
    )

    events = list(runtime.run_turn("写两次同一个文件"))

    assert len(asked) == 1
    assert asked[0].tool == "write_file"
    assert asked[0].can_remember is True
    assert asked[0].remember_scope == f"仅此文件 {(workdir / 'notes.md').resolve()}"
    assert (workdir / "notes.md").read_text(encoding="utf-8") == "b"
    assert [event.type for event in events].count("approval_required") == 1
    assert [event.type for event in events].count("tool_call_start") == 2
    assert [event.type for event in events].count("tool_call_end") == 2
    approvals = [record for record in session.records if isinstance(record, ApprovalRecord)]
    assert [(record.call_id, record.decision) for record in approvals] == [("c1", "remember")]


def test_remembered_approval_persists_across_turns_in_same_session(workdir: Path) -> None:
    runtime, session, fake, _client, asked = _runtime(
        workdir,
        [
            _write_call("c1", "a"),
            AIMessage(content="第一轮"),
            _write_call("c2", "b"),
            AIMessage(content="第二轮"),
        ],
        [ApprovalChoice.REMEMBER],
    )

    list(runtime.run_turn("写入 a"))
    assert len(asked) == 1
    assert (workdir / "notes.md").read_text(encoding="utf-8") == "a"

    events = list(runtime.run_turn("写入 b"))

    assert len(asked) == 1
    assert (workdir / "notes.md").read_text(encoding="utf-8") == "b"
    assert all(event.type != "approval_required" for event in events)
    approvals = [record for record in session.records if isinstance(record, ApprovalRecord)]
    assert [record.decision for record in approvals] == ["remember"]
    assert fake.script_index == 4


def test_ask_three_consecutive_denials_stop_and_ask_user(workdir: Path) -> None:
    runtime, session, fake, client, asked = _runtime(
        workdir,
        [
            _retain_call("c1"),
            _retain_call("c2"),
            _retain_call("c3"),
            AIMessage(content="不应出现"),
        ],
        [ApprovalChoice.DENY, ApprovalChoice.DENY, ApprovalChoice.DENY],
    )

    events = list(runtime.run_turn("连续尝试三次"))

    assert len(asked) == 3
    assert client.stored == []
    assert fake.script_index == 3
    deltas = [event.text for event in events if event.type == "text_delta"]
    assert deltas[-1] == REJECTION_STOP_MESSAGE
    assert "已连续拒绝 3 次工具调用" in REJECTION_STOP_MESSAGE
    assert events[-1].type == "turn_end"
    approvals = [record for record in session.records if isinstance(record, ApprovalRecord)]
    assert [record.decision for record in approvals] == ["deny", "deny", "deny"]
    assistant = session.records[-1]
    assert isinstance(assistant, AssistantMessageRecord)
    assert assistant.content == REJECTION_STOP_MESSAGE


def test_ask_allow_resets_consecutive_rejection_counter(workdir: Path) -> None:
    runtime, _session, fake, client, asked = _runtime(
        workdir,
        [
            _retain_call("c1"),
            _retain_call("c2"),
            _retain_call("c3"),
            _retain_call("c4"),
            _retain_call("c5"),
            AIMessage(content="继续完成"),
        ],
        [
            ApprovalChoice.DENY,
            ApprovalChoice.DENY,
            ApprovalChoice.ALLOW,
            ApprovalChoice.DENY,
            ApprovalChoice.DENY,
        ],
    )

    events = list(runtime.run_turn("尝试五次"))

    assert len(asked) == 5
    assert client.stored == ["用户偏好 uv"]
    assert fake.script_index == 6
    deltas = "".join(event.text or "" for event in events if event.type == "text_delta")
    assert deltas == "继续完成"
    assert REJECTION_STOP_MESSAGE not in deltas
    assert events[-1].type == "turn_end"


def test_ask_non_interactive_fails_closed_and_next_turn_recovers(workdir: Path) -> None:
    runtime, session, fake, client, _ = _runtime(
        workdir,
        [_retain_call("c1"), AIMessage(content="不会执行")],
        approve=non_interactive_approval,
    )

    events: list[Event] = []
    with pytest.raises(ApprovalError) as exc_info:
        for event in runtime.run_turn("记住我偏好 uv"):
            events.append(event)

    error = exc_info.value
    assert error.code == "approval_unavailable"
    assert "--approval readonly" in error.message
    assert "--approval auto" in error.message
    assert client.stored == []
    assert fake.script_index == 1
    assert events[-1].type == "error"
    assert events[-1].code == "approval_unavailable"
    assert any(event.type == "tool_call_end" and event.ok is False for event in events)
    records = session.records
    assert [type(record) for record in records] == [
        UserMessageRecord,
        ToolCallRecord,
        ToolResultRecord,
    ]
    result = records[2]
    assert isinstance(result, ToolResultRecord)
    assert result.ok is False

    fake.script.append(AIMessage(content="已恢复"))
    recovery_events = list(runtime.run_turn("换一种做法"))
    assert recovery_events[-1].type == "turn_end"
    seen = fake.seen_messages[-1]
    tool_messages = [message for message in seen if isinstance(message, ToolMessage)]
    assert len(tool_messages) == 1
    assert "非交互模式" in str(tool_messages[0].content)
    assert any("换一种做法" in str(message.content) for message in seen)


def test_readonly_policy_hides_write_tool_and_never_asks(workdir: Path) -> None:
    def fail_approval(request: ApprovalRequest) -> ApprovalChoice:
        raise AssertionError(f"readonly 不应请求审批：{request.tool}")

    runtime, session, fake, client, _ = _runtime(
        workdir,
        [AIMessage(content="只读回答")],
        approval="readonly",
        approve=fail_approval,
    )

    events = list(runtime.run_turn("你好"))

    bound = set(fake.bound_tool_names[-1])
    assert "hindsight_retain" not in bound
    assert {"hindsight_recall", "hindsight_reflect"} <= bound
    assert all(event.type != "approval_required" for event in events)
    assert client.stored == []
    assert not any(isinstance(record, ApprovalRecord) for record in session.records)


def test_auto_policy_runs_write_tool_without_approval(workdir: Path) -> None:
    def fail_approval(request: ApprovalRequest) -> ApprovalChoice:
        raise AssertionError(f"auto 不应请求审批：{request.tool}")

    runtime, session, _fake, client, _ = _runtime(
        workdir,
        [_retain_call("c1"), AIMessage(content="已完成")],
        approval="auto",
        approve=fail_approval,
    )

    events = list(runtime.run_turn("记住我偏好 uv"))

    assert client.stored == ["用户偏好 uv"]
    assert all(event.type != "approval_required" for event in events)
    assert not any(isinstance(record, ApprovalRecord) for record in session.records)
    deltas = "".join(event.text or "" for event in events if event.type == "text_delta")
    assert deltas == "已完成"


def test_switch_session_clears_remembered_approvals(workdir: Path) -> None:
    runtime, first_session, _fake, _client, asked = _runtime(
        workdir,
        [
            _write_call("c1", "a"),
            AIMessage(content="第一轮"),
            _write_call("c2", "b"),
            AIMessage(content="第二轮"),
        ],
        [ApprovalChoice.REMEMBER, ApprovalChoice.ALLOW],
    )
    list(runtime.run_turn("写入 a"))
    assert len(asked) == 1
    assert (workdir / "notes.md").read_text(encoding="utf-8") == "a"

    second_session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    runtime.switch_session(second_session)
    events = list(runtime.run_turn("写入 b"))

    assert len(asked) == 2
    assert (workdir / "notes.md").read_text(encoding="utf-8") == "b"
    assert [event.type for event in events].count("approval_required") == 1
    assert first_session.meta.id != second_session.meta.id


def test_switch_session_to_another_workspace_scopes_remembered_approvals_to_it(
    workdir: Path, tmp_path: Path
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    runtime, _session, _fake, _client, asked = _runtime(
        workdir,
        [
            _write_call("c1", "a"),
            AIMessage(content="第一轮"),
            _write_call("c2", "b"),
            AIMessage(content="第二轮"),
            _write_call("c3", "c"),
            AIMessage(content="第三轮"),
        ],
        [ApprovalChoice.REMEMBER, ApprovalChoice.REMEMBER, ApprovalChoice.ALLOW],
    )
    list(runtime.run_turn("写入 a"))
    assert asked[0].remember_scope == f"仅此文件 {(workdir / 'notes.md').resolve()}"

    runtime.switch_session(SessionStore().create(cwd=other, workspace_extra_dirs=[], model="m"))
    events = list(runtime.run_turn("写入 b"))

    assert len(asked) == 2
    assert asked[1].remember_scope == f"仅此文件 {(other / 'notes.md').resolve()}"
    assert (other / "notes.md").read_text(encoding="utf-8") == "b"

    events = list(runtime.run_turn("写入 c"))

    assert len(asked) == 2
    assert all(event.type != "approval_required" for event in events)
    assert (other / "notes.md").read_text(encoding="utf-8") == "c"
