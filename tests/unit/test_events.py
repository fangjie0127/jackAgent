from __future__ import annotations

import json
from datetime import datetime, timedelta

from jackagent.core.events import Event, EventFactory


def test_event_to_dict_omits_none_and_is_json_serializable() -> None:
    event = Event(
        type="text_delta",
        seq=1,
        ts="2026-01-01T00:00:00+00:00",
        session_id="s1",
        text="你好",
    )
    data = event.to_dict()
    assert data == {
        "type": "text_delta",
        "seq": 1,
        "ts": "2026-01-01T00:00:00+00:00",
        "session_id": "s1",
        "text": "你好",
    }
    assert "tool" not in data
    assert json.loads(json.dumps(data, ensure_ascii=False)) == data


def test_event_factory_builds_all_event_types_with_monotonic_seq() -> None:
    factory = EventFactory("sess-1", clock=lambda: "2026-01-01T00:00:00+00:00")
    events = [
        factory.text_delta("增量"),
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
            text="文件内容",
            duration_ms=12,
        ),
        factory.turn_end({"input": 10, "output": 4}),
        factory.error("auth", "鉴权失败"),
        factory.memory_warning("memory_recall_degraded", "长期记忆服务不可用"),
    ]
    assert [event.seq for event in events] == [1, 2, 3, 4, 5, 6]
    assert all(event.session_id == "sess-1" for event in events)
    assert all(event.ts == "2026-01-01T00:00:00+00:00" for event in events)
    assert factory.session_id == "sess-1"

    text_event, start_event, end_event, end_turn, error_event, warning_event = events
    assert text_event.type == "text_delta"
    assert text_event.text == "增量"
    assert start_event.type == "tool_call_start"
    assert start_event.call_id == "c1"
    assert start_event.tool == "read_file"
    assert start_event.args == {"file_path": "README.md"}
    assert start_event.risk == "readonly"
    assert end_event.type == "tool_call_end"
    assert end_event.ok is True
    assert end_event.duration_ms == 12
    assert end_event.text == "文件内容"
    assert end_turn.type == "turn_end"
    assert end_turn.usage == {"input": 10, "output": 4}
    assert error_event.type == "error"
    assert error_event.code == "auth"
    assert error_event.message == "鉴权失败"
    assert warning_event.type == "memory_warning"
    assert warning_event.code == "memory_recall_degraded"
    assert warning_event.message == "长期记忆服务不可用"


def test_event_factory_default_timestamp_is_utc_iso8601() -> None:
    event = EventFactory("s").text_delta("x")
    parsed = datetime.fromisoformat(event.ts)
    assert parsed.tzinfo is not None
    assert parsed.utcoffset() == timedelta(0)
