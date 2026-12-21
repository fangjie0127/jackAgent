from __future__ import annotations

from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from jackagent.config import Config
from jackagent.core.events import EventFactory
from jackagent.core.runner import SessionRuntime
from jackagent.core.session import SessionStore, ToolCallRecord, ToolResultRecord
from jackagent.tools.ask_user import non_interactive_ask
from jackagent.tools.registry import ToolRegistry
from jackagent.ui.render import TextRenderer
from tests.unit.fakes import ScriptedChatModel


def _make_runtime(
    workdir: Path,
    fake: ScriptedChatModel,
    *,
    config: Config | None = None,
) -> SessionRuntime:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    return SessionRuntime(
        config=Config() if config is None else config,
        session=session,
        model_name="m",
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=None,
    )


def test_registry_enables_write_todos_by_default_and_disables_with_todo_group() -> None:
    registry = ToolRegistry.resolve(Config(), memory_available=True, office_available=True)
    assert registry.is_enabled("write_todos") is True
    assert registry.meta("write_todos") is not None
    assert registry.enabled_names("todo") == ["write_todos"]

    disabled = Config.model_validate({"tools": {"enabled": ["fs", "shell"]}})
    disabled_registry = ToolRegistry.resolve(disabled, memory_available=True, office_available=True)
    assert disabled_registry.is_enabled("write_todos") is False
    assert disabled_registry.enabled_names("todo") == []


def test_model_binds_write_todos_when_enabled(workdir: Path) -> None:
    fake = ScriptedChatModel(script=[AIMessage(content="回答")])
    runtime = _make_runtime(workdir, fake)

    list(runtime.run_turn("你好"))

    assert "write_todos" in fake.bound_tool_names[-1]


def test_model_omits_write_todos_when_todo_group_disabled(workdir: Path) -> None:
    config = Config.model_validate({"tools": {"enabled": ["fs", "shell", "ask_user"]}})
    fake = ScriptedChatModel(script=[AIMessage(content="回答")])
    runtime = _make_runtime(workdir, fake, config=config)

    list(runtime.run_turn("你好"))

    assert "write_todos" not in fake.bound_tool_names[-1]


def test_scripted_write_todos_tool_call_produces_events_and_records(workdir: Path) -> None:
    todos = [
        {"content": "读取 README", "status": "completed"},
        {"content": "总结内容", "status": "in_progress"},
        {"content": "给出建议", "status": "pending"},
    ]
    fake = ScriptedChatModel(
        script=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "write_todos",
                        "args": {"todos": todos},
                        "id": "call_todos",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content="任务清单已更新"),
        ]
    )
    runtime = _make_runtime(workdir, fake)

    events = list(runtime.run_turn("列一个计划"))
    start_event = events[0]
    end_event = events[1]
    assert start_event.type == "tool_call_start"
    assert start_event.tool == "write_todos"
    assert start_event.args == {"todos": todos}
    assert start_event.risk == "readonly"
    assert end_event.type == "tool_call_end"
    assert end_event.tool == "write_todos"
    assert end_event.ok is True
    assert "Updated todo list" in (end_event.text or "")

    records = runtime.session.records
    call_record = next(record for record in records if isinstance(record, ToolCallRecord))
    assert isinstance(call_record, ToolCallRecord)
    assert call_record.name == "write_todos"
    assert call_record.args == {"todos": todos}
    result_record = next(record for record in records if isinstance(record, ToolResultRecord))
    assert isinstance(result_record, ToolResultRecord)
    assert result_record.name == "write_todos"
    assert result_record.ok is True


def test_text_renderer_displays_todo_progress(capsys: pytest.CaptureFixture[str]) -> None:
    renderer = TextRenderer()
    factory = EventFactory("s1")
    todos = [
        {"content": "读取 README", "status": "completed"},
        {"content": "总结内容", "status": "in_progress"},
        {"content": "给出建议", "status": "pending"},
    ]
    renderer.on_event(
        factory.tool_call_start(
            call_id="c1",
            tool="write_todos",
            args={"todos": todos},
            risk="readonly",
        )
    )

    captured = capsys.readouterr()
    assert "工具调用 write_todos" in captured.out
    assert "任务进度：1/3" in captured.out
    assert "[完成] 读取 README" in captured.out
    assert "[进行中] 总结内容" in captured.out
    assert "[待办] 给出建议" in captured.out


def test_text_renderer_handles_malformed_todo_args(
    capsys: pytest.CaptureFixture[str],
) -> None:
    renderer = TextRenderer()
    factory = EventFactory("s1")
    renderer.on_event(
        factory.tool_call_start(
            call_id="c1",
            tool="write_todos",
            args={"todos": "not-a-list"},
            risk="readonly",
        )
    )
    renderer.on_event(
        factory.tool_call_start(
            call_id="c2",
            tool="write_todos",
            args={"todos": [{"content": "异常项", "status": "mystery"}, "bad"]},
            risk="readonly",
        )
    )

    captured = capsys.readouterr()
    assert "工具调用 write_todos" in captured.out
    assert "任务进度：0/1" in captured.out
    assert "[待办] 异常项" in captured.out
