from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Collection, Sequence
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from typer.testing import CliRunner

from jackagent import cli as cli_module
from jackagent.cli import app
from jackagent.config import Config, ModelConfig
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
from jackagent.security.policy import ApprovalChoice, ApprovalRequest
from jackagent.tools import office as office_module
from jackagent.tools.ask_user import non_interactive_ask
from tests.unit.fakes import ScriptedChatModel

runner = CliRunner()


def _config(approval: str = "auto") -> Config:
    return Config.model_validate(
        {
            "agent": {"approval": approval},
            "memory": {"auto_recall": False, "auto_retain": False},
        }
    )


def _call(name: str, args: dict[str, Any], call_id: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
    )


def _task_call(subagent_type: str, description: str, call_id: str = "call-task") -> AIMessage:
    return _call(
        "task",
        {"description": description, "subagent_type": subagent_type},
        call_id,
    )


def _runtime(
    workdir: Path,
    script: Sequence[AIMessage],
    *,
    approval: str = "auto",
    approve: Callable[[ApprovalRequest], ApprovalChoice] | None = None,
) -> tuple[SessionRuntime, Session, ScriptedChatModel]:
    fake = ScriptedChatModel(script=list(script))
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    runtime = SessionRuntime(
        config=_config(approval),
        session=session,
        model_name="m",
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=None,
        approve=approve,
    )
    return runtime, session, fake


def _completed(stdout: str) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=["officecli"],
        returncode=0,
        stdout=stdout,
        stderr="",
    )


def _trace_records(home_dir: Path, session_id: str) -> list[dict[str, Any]]:
    path = home_dir / ".jackagent" / "traces" / f"{session_id}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_main_delegates_to_explore_and_returns_final_answer(workdir: Path, home_dir: Path) -> None:
    (workdir / "README.md").write_text("hello world\n", encoding="utf-8")
    runtime, session, fake = _runtime(
        workdir,
        [
            _task_call("explore", "在代码库中找到 README 并总结内容"),
            _call("read_file", {"file_path": "README.md"}, "sub-1"),
            AIMessage(content="结论：README.md 包含 hello world"),
            AIMessage(content="最终回答：README 里是 hello world"),
        ],
    )

    events = list(runtime.run_turn("找一下 README 写了什么"))

    assert [event.seq for event in events] == list(range(1, len(events) + 1))
    deltas = "".join(event.text or "" for event in events if event.type == "text_delta")
    assert deltas == "最终回答：README 里是 hello world"

    task_start = next(event for event in events if event.type == "tool_call_start")
    assert task_start.tool == "task"
    assert task_start.agent is None
    assert task_start.parent_call_id is None

    nested_start = next(
        event for event in events if event.type == "tool_call_start" and event.tool == "read_file"
    )
    assert nested_start.agent == "explore"
    assert nested_start.parent_call_id == "call-task"

    nested_end = next(
        event for event in events if event.type == "tool_call_end" and event.tool == "read_file"
    )
    assert nested_end.agent == "explore"
    assert nested_end.parent_call_id == "call-task"
    assert nested_end.ok is True

    task_end = next(
        event for event in events if event.type == "tool_call_end" and event.agent is None
    )
    assert task_end.tool == "task"
    assert task_end.ok is True
    assert task_end.text == "结论：README.md 包含 hello world"
    assert events[-1].type == "turn_end"

    assert ["glob", "grep", "ls", "read_file"] in [sorted(names) for names in fake.bound_tool_names]
    records = session.records
    assert [type(record) for record in records] == [
        UserMessageRecord,
        ToolCallRecord,
        ToolResultRecord,
        AssistantMessageRecord,
    ]
    tool_call = records[1]
    assert isinstance(tool_call, ToolCallRecord)
    assert tool_call.name == "task"
    tool_result = records[2]
    assert isinstance(tool_result, ToolResultRecord)
    assert tool_result.content == "结论：README.md 包含 hello world"
    assistant = records[3]
    assert isinstance(assistant, AssistantMessageRecord)
    assert assistant.content == "最终回答：README 里是 hello world"

    trace_tools = [
        record
        for record in _trace_records(home_dir, session.meta.id)
        if record["span"] == "tool_call"
    ]
    assert [(record["name"], record.get("agent")) for record in trace_tools] == [
        ("read_file", "explore"),
        ("task", None),
    ]
    assert trace_tools[0]["parent_call_id"] == "call-task"


def test_explore_is_readonly_and_respects_workspace_boundary(workdir: Path, tmp_path: Path) -> None:
    outside = tmp_path / "secret.txt"
    outside.write_text("secret", encoding="utf-8")
    runtime, session, _fake = _runtime(
        workdir,
        [
            _task_call("explore", "尝试写入文件并读取工作区外的文件"),
            _call("write_file", {"file_path": "x.txt", "content": "boom"}, "sub-1"),
            _call("read_file", {"file_path": str(outside)}, "sub-2"),
            AIMessage(content="未找到"),
            AIMessage(content="最终回答"),
        ],
    )

    events = list(runtime.run_turn("找一下"))

    assert not (workdir / "x.txt").exists()
    nested_ends = [
        event for event in events if event.type == "tool_call_end" and event.agent == "explore"
    ]
    assert [event.tool for event in nested_ends] == ["write_file", "read_file"]
    assert all(event.parent_call_id == "call-task" for event in nested_ends)
    assert all(event.ok is False for event in nested_ends)
    write_end, read_end = nested_ends
    assert "not a valid tool" in (write_end.text or "")
    assert "路径越界" in (read_end.text or "")
    deltas = "".join(event.text or "" for event in events if event.type == "text_delta")
    assert deltas == "最终回答"
    assert [type(record) for record in session.records] == [
        UserMessageRecord,
        ToolCallRecord,
        ToolResultRecord,
        AssistantMessageRecord,
    ]


def test_office_worker_runs_multistep_document_task(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    info = office_module.OfficeCliInfo(path="/usr/bin/officecli", version="1.0.137", supported=True)
    monkeypatch.setattr(office_module, "detect_officecli", lambda env_passthrough: info)
    calls: list[list[str]] = []

    def fake_process(
        args: list[str], timeout: int, env_passthrough: Collection[str]
    ) -> subprocess.CompletedProcess[str]:
        calls.append(list(args))
        if args[1] == "create":
            return _completed('{"success": true, "data": "Created"}')
        return _completed('{"success": true, "data": "Updated"}')

    monkeypatch.setattr(office_module, "_run_process", fake_process)
    runtime, session, _fake = _runtime(
        workdir,
        [
            _task_call("office-worker", "生成 report.docx 并写入一段正文"),
            _call("office_create", {"path": "report.docx"}, "sub-1"),
            _call(
                "office_edit",
                {
                    "command": "add",
                    "args": ["report.docx", "--parent", "/", "--type", "paragraph"],
                },
                "sub-2",
            ),
            AIMessage(content="已生成 report.docx 并通过校验"),
            AIMessage(content="完成：report.docx 已生成"),
        ],
    )

    events = list(runtime.run_turn("帮我生成 report.docx"))

    nested_starts = [event for event in events if event.type == "tool_call_start" and event.agent]
    nested_ends = [event for event in events if event.type == "tool_call_end" and event.agent]
    assert [event.tool for event in nested_starts] == ["office_create", "office_edit"]
    assert [event.tool for event in nested_ends] == ["office_create", "office_edit"]
    assert all(event.agent == "office-worker" for event in [*nested_starts, *nested_ends])
    assert all(event.parent_call_id == "call-task" for event in [*nested_starts, *nested_ends])
    assert all(event.ok is True for event in nested_ends)

    task_end = next(
        event for event in events if event.type == "tool_call_end" and event.agent is None
    )
    assert task_end.tool == "task"
    assert task_end.text == "已生成 report.docx 并通过校验"
    deltas = "".join(event.text or "" for event in events if event.type == "text_delta")
    assert deltas == "完成：report.docx 已生成"

    assert [call[1] for call in calls] == ["create", "add"]
    assert calls[0][2] == str((workdir / "report.docx").resolve())
    assert [type(record) for record in session.records] == [
        UserMessageRecord,
        ToolCallRecord,
        ToolResultRecord,
        AssistantMessageRecord,
    ]


def test_office_worker_inherits_approval_policy_and_workspace_boundary(
    workdir: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "escape.txt"
    asked: list[ApprovalRequest] = []

    def approve(request: ApprovalRequest) -> ApprovalChoice:
        asked.append(request)
        return ApprovalChoice.ALLOW

    runtime, session, _fake = _runtime(
        workdir,
        [
            _task_call("office-worker", "写入 out.txt 并尝试写入工作区外文件"),
            _call("write_file", {"file_path": "out.txt", "content": "hi"}, "sub-1"),
            _call("write_file", {"file_path": str(outside), "content": "nope"}, "sub-2"),
            AIMessage(content="已写入 out.txt"),
            AIMessage(content="完成"),
        ],
        approval="ask",
        approve=approve,
    )

    events = list(runtime.run_turn("写 out.txt"))

    assert (workdir / "out.txt").read_text(encoding="utf-8") == "hi"
    assert not outside.exists()
    assert [(request.tool, request.agent) for request in asked] == [
        ("task", None),
        ("write_file", "office-worker"),
    ]
    approval_events = [event for event in events if event.type == "approval_required"]
    assert [(event.tool, event.agent, event.parent_call_id) for event in approval_events] == [
        ("task", None, None),
        ("write_file", "office-worker", "call-task"),
    ]
    nested_ends = [event for event in events if event.type == "tool_call_end" and event.agent]
    assert [event.ok for event in nested_ends] == [True, False]
    assert "路径越界" in (nested_ends[1].text or "")
    assert all(event.parent_call_id == "call-task" for event in nested_ends)
    records = session.records
    assert [type(record) for record in records] == [
        UserMessageRecord,
        ToolCallRecord,
        ApprovalRecord,
        ToolResultRecord,
        AssistantMessageRecord,
    ]
    assert isinstance(records[1], ToolCallRecord)
    assert records[1].name == "task"


def test_readonly_policy_hides_task_and_never_delegates(workdir: Path) -> None:
    def fail_approval(request: ApprovalRequest) -> ApprovalChoice:
        raise AssertionError(f"readonly 不应请求审批：{request.tool}")

    runtime, session, fake = _runtime(
        workdir,
        [_task_call("explore", "找文件"), AIMessage(content="只读回答")],
        approval="readonly",
        approve=fail_approval,
    )

    events = list(runtime.run_turn("找一下"))

    assert "task" not in fake.bound_tool_names[-1]
    assert all(event.agent is None for event in events)
    assert [event.tool for event in events if event.type == "tool_call_start"] == ["task"]
    end_event = next(event for event in events if event.type == "tool_call_end")
    assert end_event.tool == "task"
    assert end_event.ok is False
    assert "当前审批策略禁止该工具调用" in (end_event.text or "")
    assert all(event.type != "approval_required" for event in events)
    deltas = "".join(event.text or "" for event in events if event.type == "text_delta")
    assert deltas == "只读回答"
    assert [type(record) for record in session.records] == [
        UserMessageRecord,
        ToolCallRecord,
        ToolResultRecord,
        AssistantMessageRecord,
    ]


def test_builtin_subagents_cannot_reach_run_shell(workdir: Path) -> None:
    runtime, _session, _fake = _runtime(
        workdir,
        [
            _task_call("office-worker", "生成 out.txt"),
            _call("run_shell", {"command": "echo hi > out.txt"}, "sub-1"),
            AIMessage(content="完成"),
            AIMessage(content="最终回答"),
        ],
    )

    events = list(runtime.run_turn("生成 out.txt"))

    nested_end = next(
        event
        for event in events
        if event.type == "tool_call_end" and event.agent == "office-worker"
    )
    assert nested_end.tool == "run_shell"
    assert nested_end.ok is False
    assert "not a valid tool" in (nested_end.text or "")
    assert not (workdir / "out.txt").exists()
    assert all(event.type != "approval_required" for event in events)


def test_cli_json_stream_includes_nested_subagent_events(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    config_dir = workdir / ".jackagent"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "config.toml").write_text(
        '[agent]\napproval = "auto"\n[memory]\nenabled = false\n',
        encoding="utf-8",
    )
    (workdir / "README.md").write_text("hello world\n", encoding="utf-8")
    fake = ScriptedChatModel(
        script=[
            _task_call("explore", "在代码库中找到 README 并总结内容"),
            _call("read_file", {"file_path": "README.md"}, "sub-1"),
            AIMessage(content="结论：README.md 包含 hello world"),
            AIMessage(content="最终回答：README 里是 hello world"),
        ]
    )

    def fake_build(model_config: ModelConfig, api_key: str, model_name: str) -> BaseChatModel:
        return fake

    monkeypatch.setattr(cli_module, "build_chat_model", fake_build)

    result = runner.invoke(
        app, ["找一下 README", "--approval", "auto", "--no-memory", "--output-format", "json"]
    )

    assert result.exit_code == 0
    assert result.stderr == ""
    lines = result.stdout.splitlines()
    events = [json.loads(line) for line in lines]
    assert [event["seq"] for event in events] == list(range(1, len(events) + 1))
    assert events[-1]["type"] == "turn_end"
    nested = [event for event in events if event.get("agent") == "explore"]
    assert [event["tool"] for event in nested] == ["read_file", "read_file"]
    assert all(event["parent_call_id"] == "call-task" for event in nested)
    task_end = next(
        event for event in events if event["type"] == "tool_call_end" and "agent" not in event
    )
    assert task_end["tool"] == "task"
    assert task_end["text"] == "结论：README.md 包含 hello world"
    deltas = "".join(event["text"] for event in events if event["type"] == "text_delta")
    assert deltas == "最终回答：README 里是 hello world"

    sessions_dir = home_dir / ".jackagent" / "sessions"
    session_files = sorted(sessions_dir.glob("*.jsonl"))
    assert len(session_files) == 1
    records = [
        json.loads(line) for line in session_files[0].read_text(encoding="utf-8").splitlines()
    ]
    assert [record["type"] for record in records] == [
        "session_meta",
        "user_message",
        "tool_call",
        "tool_result",
        "assistant_message",
    ]
    assert records[2]["name"] == "task"
    assert records[3]["content"] == "结论：README.md 包含 hello world"
