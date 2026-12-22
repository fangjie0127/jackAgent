from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from langchain_core.outputs import LLMResult

from jackagent.config import ObservabilityConfig
from jackagent.core.observability import (
    TraceCallbackHandler,
    TraceRecorder,
    TraceStats,
    estimate_cost,
    load_trace_records,
    resolve_trace_dir,
    summarize_trace,
    trace_file_path,
)


def _read_lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_recorder_disabled_for_provider_none_or_flag_creates_no_file(tmp_path: Path) -> None:
    trace_dir = tmp_path / "traces"
    provider_none = ObservabilityConfig(provider="none", trace_dir=str(trace_dir))
    recorder = TraceRecorder(provider_none)
    recorder.bind_session("20260101-000000-abcdef")
    recorder.start_turn()
    recorder.record("turn", ok=True)
    assert recorder.enabled is False
    assert not trace_dir.exists()

    flag_off = ObservabilityConfig(trace_dir=str(trace_dir))
    recorder = TraceRecorder(flag_off, enabled=False)
    recorder.bind_session("20260101-000000-abcdef")
    recorder.record("session", model="m")
    assert recorder.enabled is False
    assert not trace_dir.exists()


def test_record_writes_jsonl_with_auto_turn_and_new_trace_id_per_bind(tmp_path: Path) -> None:
    trace_dir = tmp_path / "traces"
    config = ObservabilityConfig(trace_dir=str(trace_dir))
    recorder = TraceRecorder(config)
    recorder.bind_session("20260101-000000-abcdef")
    first_trace_id = recorder.trace_id
    assert first_trace_id is not None
    assert recorder.enabled is True
    recorder.record("session", model="m")

    assert recorder.start_turn() == 1
    recorder.record("turn", ok=True, duration_ms=5)
    assert recorder.start_turn() == 2
    recorder.record("model_call", model="m", ok=True)

    path = trace_file_path(trace_dir, "20260101-000000-abcdef")
    records = _read_lines(path)
    assert len(records) == 3
    assert all(record["session_id"] == "20260101-000000-abcdef" for record in records)
    assert all(record["trace_id"] == first_trace_id for record in records)
    assert all("ts" in record for record in records)
    assert records[0]["span"] == "session"
    assert "turn" not in records[0]
    assert records[1]["span"] == "turn"
    assert records[1]["turn"] == 1
    assert records[1]["duration_ms"] == 5
    assert records[2]["span"] == "model_call"
    assert records[2]["turn"] == 2

    recorder.bind_session("20260101-000001-abcdef")
    assert recorder.trace_id != first_trace_id
    assert recorder.current_turn == 0
    recorder.record("session", model="m")
    second_path = trace_file_path(trace_dir, "20260101-000001-abcdef")
    second_records = _read_lines(second_path)
    assert len(second_records) == 1
    assert second_records[0]["trace_id"] == recorder.trace_id


def test_redact_enabled_masks_secret_strings_and_secret_keys(tmp_path: Path) -> None:
    trace_dir = tmp_path / "traces"
    config = ObservabilityConfig(trace_dir=str(trace_dir), redact=True)
    recorder = TraceRecorder(config)
    recorder.bind_session("20260101-000000-abcdef")
    recorder.start_turn()
    recorder.record(
        "tool_call",
        name="run_shell",
        args={"command": "echo sk-1234567890abcdef", "api_key": "plain-secret"},
        output="token sk-1234567890abcdef",
    )

    path = trace_file_path(trace_dir, "20260101-000000-abcdef")
    raw = path.read_text(encoding="utf-8")
    assert "sk-1234567890abcdef" not in raw
    assert "plain-secret" not in raw
    record = _read_lines(path)[0]
    assert record["args"]["api_key"] == "***"
    assert "***" in record["args"]["command"]
    assert "***" in record["output"]


def test_redact_disabled_keeps_raw_values(tmp_path: Path) -> None:
    trace_dir = tmp_path / "traces"
    config = ObservabilityConfig(trace_dir=str(trace_dir), redact=False)
    recorder = TraceRecorder(config)
    recorder.bind_session("20260101-000000-abcdef")
    recorder.start_turn()
    recorder.record(
        "tool_call",
        name="run_shell",
        args={"command": "echo sk-1234567890abcdef", "api_key": "plain-secret"},
        output="token sk-1234567890abcdef",
    )

    record = _read_lines(trace_file_path(trace_dir, "20260101-000000-abcdef"))[0]
    assert record["args"]["api_key"] == "plain-secret"
    assert "sk-1234567890abcdef" in record["args"]["command"]
    assert "sk-1234567890abcdef" in record["output"]


def test_capture_tool_io_false_drops_args_and_output_but_keeps_counts(tmp_path: Path) -> None:
    trace_dir = tmp_path / "traces"
    config = ObservabilityConfig(trace_dir=str(trace_dir), capture_tool_io=False)
    recorder = TraceRecorder(config)
    recorder.bind_session("20260101-000000-abcdef")
    recorder.start_turn()
    recorder.record(
        "tool_call",
        name="read_file",
        args={"file_path": "README.md"},
        output="file body",
        args_chars=26,
        output_chars=9,
    )

    record = _read_lines(trace_file_path(trace_dir, "20260101-000000-abcdef"))[0]
    assert "args" not in record
    assert "output" not in record
    assert record["args_chars"] == 26
    assert record["output_chars"] == 9


def test_capture_tool_io_true_keeps_args_and_output(tmp_path: Path) -> None:
    trace_dir = tmp_path / "traces"
    config = ObservabilityConfig(trace_dir=str(trace_dir), capture_tool_io=True)
    recorder = TraceRecorder(config)
    recorder.bind_session("20260101-000000-abcdef")
    recorder.start_turn()
    recorder.record(
        "tool_call",
        name="read_file",
        args={"file_path": "README.md"},
        output="file body",
    )

    record = _read_lines(trace_file_path(trace_dir, "20260101-000000-abcdef"))[0]
    assert record["args"] == {"file_path": "README.md"}
    assert record["output"] == "file body"


def test_write_failure_warns_once_without_raising(tmp_path: Path) -> None:
    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory", encoding="utf-8")
    warnings: list[str] = []
    config = ObservabilityConfig(trace_dir=str(blocked))
    recorder = TraceRecorder(config, warn=warnings.append)
    recorder.bind_session("20260101-000000-abcdef")
    recorder.record("session", model="m")
    recorder.record("turn", ok=True)
    recorder.record("tool_call", name="read_file", ok=True)

    assert len(warnings) == 1
    assert "trace 写入失败" in warnings[0]
    assert "不影响对话" in warnings[0]
    assert recorder.enabled is False


def test_callback_handler_uses_llm_output_usage_fallback(tmp_path: Path) -> None:
    trace_dir = tmp_path / "traces"
    recorder = TraceRecorder(ObservabilityConfig(trace_dir=str(trace_dir)))
    recorder.bind_session("20260101-000000-abcdef")
    recorder.start_turn()
    handler = TraceCallbackHandler(recorder, model_name=lambda: "m")
    run_id = uuid4()
    handler.on_chat_model_start({}, [], run_id=run_id)
    response = LLMResult(
        generations=[],
        llm_output={"token_usage": {"prompt_tokens": 12, "completion_tokens": 3}},
    )
    handler.on_llm_end(response, run_id=run_id)

    record = _read_lines(trace_file_path(trace_dir, "20260101-000000-abcdef"))[0]
    assert record["span"] == "model_call"
    assert record["model"] == "m"
    assert record["ok"] is True
    assert record["input_tokens"] == 12
    assert record["output_tokens"] == 3
    assert record["total_tokens"] == 15


def test_summarize_trace_counts_tokens_and_durations() -> None:
    records: list[dict[str, Any]] = [
        {"session_id": "s1", "span": "session"},
        {"session_id": "s1", "span": "turn", "duration_ms": 10, "input_tokens": 999},
        {"session_id": "s1", "span": "model_call", "duration_ms": 5, "input_tokens": 10},
        {"session_id": "s1", "span": "model_call", "duration_ms": 7, "output_tokens": 4},
        {"session_id": "s1", "span": "tool_call", "duration_ms": 3},
        {"session_id": "s1", "span": "memory", "duration_ms": -1},
        {"session_id": "s2", "span": "turn", "duration_ms": True},
        {"session_id": "s2", "span": "approval", "duration_ms": 2},
        {"session_id": "s2", "span": "compaction", "duration_ms": 4},
        {"session_id": "s2", "span": "turn", "duration_ms": 20},
    ]
    stats = summarize_trace(records)
    assert stats == TraceStats(
        sessions=2,
        turns=3,
        model_calls=2,
        tool_calls=1,
        approvals=1,
        memory_calls=1,
        compactions=1,
        input_tokens=10,
        output_tokens=4,
        turn_duration_ms=30,
        model_duration_ms=12,
        tool_duration_ms=3,
        approval_duration_ms=2,
        memory_duration_ms=0,
        compaction_duration_ms=4,
    )


def test_summarize_trace_falls_back_to_turn_tokens_without_model_calls() -> None:
    records: list[dict[str, Any]] = [
        {"session_id": "s1", "span": "turn", "input_tokens": 30, "output_tokens": 12},
        {"session_id": "s1", "span": "turn", "input_tokens": 5, "output_tokens": 1},
    ]
    stats = summarize_trace(records)
    assert stats.model_calls == 0
    assert stats.input_tokens == 35
    assert stats.output_tokens == 13


def test_estimate_cost_uses_configured_prices() -> None:
    config = ObservabilityConfig(input_cost_per_1m_tokens=1.0, output_cost_per_1m_tokens=2.0)
    stats = TraceStats(input_tokens=1_000_000, output_tokens=500_000)
    assert estimate_cost(stats, config) == 2.0
    assert estimate_cost(TraceStats(), ObservabilityConfig()) == 0.0


def test_load_trace_records_filters_session_and_skips_bad_lines(tmp_path: Path) -> None:
    trace_dir = tmp_path / "traces"
    trace_dir.mkdir()
    (trace_dir / "s1.jsonl").write_text(
        '{"session_id":"s1","span":"turn"}\n'
        "\n"
        "not json\n"
        "[1, 2]\n"
        '{"session_id":"s1","span":"model_call"}\n',
        encoding="utf-8",
    )
    (trace_dir / "s2.jsonl").write_text('{"session_id":"s2","span":"turn"}\n', encoding="utf-8")

    all_records = load_trace_records(trace_dir)
    assert [record["session_id"] for record in all_records] == ["s1", "s1", "s2"]
    filtered = load_trace_records(trace_dir, "s2")
    assert [record["session_id"] for record in filtered] == ["s2"]
    assert load_trace_records(trace_dir, "missing") == []
    assert load_trace_records(tmp_path / "absent") == []


def test_resolve_trace_dir_expands_user(home_dir: Path) -> None:
    config = ObservabilityConfig(trace_dir="~/custom/traces")
    assert resolve_trace_dir(config) == home_dir / "custom" / "traces"
