from __future__ import annotations

import json

import pytest

from jackagent.core.events import EventFactory
from jackagent.ui.render import JsonRenderer, TextRenderer


def test_text_renderer_streams_text_and_tool_cards(capsys: pytest.CaptureFixture[str]) -> None:
    renderer = TextRenderer()
    factory = EventFactory("s1")
    events = [
        factory.tool_call_start(
            call_id="c1",
            tool="read_file",
            args={"file_path": "README.md"},
            risk="readonly",
        ),
        factory.tool_call_end(
            call_id="c1",
            tool="read_file",
            ok=True,
            text="hello world",
            duration_ms=12,
        ),
        factory.text_delta("你好"),
        factory.text_delta("，世界"),
        factory.turn_end({"input": 1, "output": 2}),
    ]
    for event in events:
        renderer.on_event(event)

    captured = capsys.readouterr()
    assert "工具调用 read_file" in captured.out
    assert "README.md" in captured.out
    assert "工具结果 read_file 成功" in captured.out
    assert "12ms" in captured.out
    assert "你好，世界" in captured.out
    assert captured.err == ""


def test_text_renderer_prints_failed_tool_result(capsys: pytest.CaptureFixture[str]) -> None:
    renderer = TextRenderer()
    factory = EventFactory("s1")
    renderer.on_event(
        factory.tool_call_end(
            call_id="c1",
            tool="read_file",
            ok=False,
            text="文件不存在",
            duration_ms=5,
        )
    )
    captured = capsys.readouterr()
    assert "工具结果 read_file 失败" in captured.out
    assert "文件不存在" in captured.out


def test_text_renderer_prefixes_nested_subagent_tool_lines(
    capsys: pytest.CaptureFixture[str],
) -> None:
    renderer = TextRenderer()
    factory = EventFactory("s1")
    renderer.on_event(
        factory.tool_call_start(
            call_id="c1",
            tool="read_file",
            args={"file_path": "README.md"},
            risk="readonly",
            agent="explore",
            parent_call_id="call-task",
        )
    )
    renderer.on_event(
        factory.tool_call_end(
            call_id="c1",
            tool="read_file",
            ok=True,
            text="hello world",
            duration_ms=2,
            agent="explore",
            parent_call_id="call-task",
        )
    )
    captured = capsys.readouterr()
    assert "→ [explore] 工具调用 read_file" in captured.out
    assert "← [explore] 工具结果 read_file 成功 · 2ms" in captured.out
    assert captured.err == ""


def test_text_renderer_renders_memory_warning(capsys: pytest.CaptureFixture[str]) -> None:
    renderer = TextRenderer()
    event = EventFactory("s1").memory_warning("memory_recall_degraded", "长期记忆服务不可用")

    renderer.on_event(event)

    captured = capsys.readouterr()
    assert "警告：长期记忆降级" in captured.out
    assert "memory_recall_degraded" in captured.out
    assert "长期记忆服务不可用" in captured.out
    assert captured.err == ""


def test_text_renderer_separates_error_and_human_output(
    capsys: pytest.CaptureFixture[str],
) -> None:
    renderer = TextRenderer()
    factory = EventFactory("s1")
    renderer.on_event(factory.error("auth", "模型鉴权失败"))
    renderer.human("普通提示")

    captured = capsys.readouterr()
    assert "模型鉴权失败" in captured.err
    assert "模型鉴权失败" not in captured.out
    assert "普通提示" in captured.out


def test_json_renderer_writes_events_to_stdout_and_human_output_to_stderr(
    capsys: pytest.CaptureFixture[str],
) -> None:
    renderer = JsonRenderer()
    factory = EventFactory("s1")
    delta = factory.text_delta("你好")
    start = factory.tool_call_start(
        call_id="c1",
        tool="read_file",
        args={"file_path": "README.md"},
        risk="readonly",
    )
    renderer.on_event(delta)
    renderer.on_event(start)
    renderer.human("人类提示")
    renderer.error("出错了")

    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert len(lines) == 2
    parsed = [json.loads(line) for line in lines]
    assert parsed[0] == delta.to_dict()
    assert parsed[1] == start.to_dict()
    for item in parsed:
        assert {"type", "seq", "ts", "session_id"} <= set(item)
    assert "人类提示" not in captured.out
    assert "人类提示" in captured.err
    assert "出错了" in captured.err


def test_json_renderer_error_event_also_writes_human_error_to_stderr(
    capsys: pytest.CaptureFixture[str],
) -> None:
    renderer = JsonRenderer()
    event = EventFactory("s1").error("network", "网络错误：无法连接")
    renderer.on_event(event)

    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed["type"] == "error"
    assert parsed["code"] == "network"
    assert "网络错误：无法连接" in captured.err


def test_json_renderer_serializes_memory_warning(capsys: pytest.CaptureFixture[str]) -> None:
    renderer = JsonRenderer()
    event = EventFactory("s1").memory_warning("memory_retain_degraded", "长期记忆服务不可用")

    renderer.on_event(event)

    captured = capsys.readouterr()
    parsed = json.loads(captured.out)
    assert parsed == event.to_dict()
    assert parsed["type"] == "memory_warning"
    assert parsed["code"] == "memory_retain_degraded"
