from __future__ import annotations

import json
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from jackagent.config import Config
from jackagent.core.compaction import (
    RETAINED_TURNS,
    SUMMARY_PREFIX,
    TOOL_RESULT_INDEX_HEADER,
    find_compaction_cutoff,
    should_auto_compact,
)
from jackagent.core.runner import SessionRuntime, history_from_records
from jackagent.core.session import (
    AssistantMessageRecord,
    Session,
    SessionStore,
    SummaryRecord,
    UserMessageRecord,
    session_tmp_dir,
)
from jackagent.tools.ask_user import non_interactive_ask
from jackagent.ui.render import TextRenderer
from jackagent.ui.repl import InputFn, run_repl
from tests.unit.fakes import ScriptedChatModel


def _make_runtime(
    workdir: Path,
    fake: ScriptedChatModel,
    *,
    config: Config | None = None,
) -> tuple[SessionRuntime, Session]:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    runtime = SessionRuntime(
        config=Config() if config is None else config,
        session=session,
        model_name="m",
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=None,
    )
    return runtime, session


def _append_turns(
    session: Session,
    count: int,
    *,
    last_usage: dict[str, int] | None = None,
) -> None:
    for index in range(1, count + 1):
        session.append_user_message(f"第{index}轮问题")
        usage = last_usage if index == count else None
        session.append_assistant_message(f"第{index}轮回答", usage)


def _input_fn(lines: list[str]) -> InputFn:
    remaining = list(lines)

    def read(prompt: str) -> str | None:
        if not remaining:
            return None
        return remaining.pop(0)

    return read


def test_find_compaction_cutoff_keeps_last_six_turns(home_dir: Path, workdir: Path) -> None:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    _append_turns(session, RETAINED_TURNS)
    assert find_compaction_cutoff(session.records) is None

    session.append_user_message("第7轮问题")
    session.append_assistant_message("第7轮回答")
    cutoff = find_compaction_cutoff(session.records)
    assert cutoff is not None
    first_kept = session.records[cutoff]
    assert isinstance(first_kept, UserMessageRecord)
    assert first_kept.content == "第2轮问题"
    kept_user_messages = [
        record for record in session.records[cutoff:] if isinstance(record, UserMessageRecord)
    ]
    assert [record.content for record in kept_user_messages] == [
        f"第{index}轮问题" for index in range(2, 8)
    ]


def test_history_from_records_replaces_old_messages_with_summary(
    home_dir: Path, workdir: Path
) -> None:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    _append_turns(session, 7)
    replaced_until = session.records[1].ts
    session.append_summary(content="早期摘要内容", replaced_until=replaced_until)

    messages = history_from_records(session.records)

    first = messages[0]
    assert isinstance(first, HumanMessage)
    assert isinstance(first.content, str)
    assert first.content.startswith(SUMMARY_PREFIX)
    assert "早期摘要内容" in first.content
    contents = [str(message.content) for message in messages]
    assert not any("第1轮问题" in content for content in contents)
    assert not any("第1轮回答" in content for content in contents)
    assert any("第2轮问题" in content for content in contents)
    assert [type(message).__name__ for message in messages] == [
        "HumanMessage",
        *(["HumanMessage", "AIMessage"] * 6),
    ]


def test_compact_preserves_unfinished_tool_call_and_writes_summary_jsonl(
    home_dir: Path, workdir: Path
) -> None:
    fake = ScriptedChatModel(
        script=[AIMessage(content="摘要：读取任务未完成"), AIMessage(content="后续回答")]
    )
    runtime, session = _make_runtime(workdir, fake)
    session.append_user_message("第1轮问题")
    session.append_tool_call(
        call_id="call_unfinished",
        name="read_file",
        args={"file_path": "a.py"},
        risk="readonly",
    )
    session.append_assistant_message("第1轮回答")
    _append_turns_from(session, 2, 7)

    result = runtime.compact()

    assert result is not None
    assert result.content == "摘要：读取任务未完成"
    assert result.replaced_count == 3
    last_record = session.records[-1]
    assert isinstance(last_record, SummaryRecord)
    assert last_record.content == "摘要：读取任务未完成"
    lines = session.path.read_text(encoding="utf-8").splitlines()
    summary_line = json.loads(lines[-1])
    assert summary_line["type"] == "summary"
    assert summary_line["content"] == "摘要：读取任务未完成"
    assert summary_line["replaced_until"] == session.records[2].ts

    list(runtime.run_turn("第8轮问题"))

    seen = fake.seen_messages[-1]
    contents = [str(message.content) for message in seen]
    assert any(SUMMARY_PREFIX in content for content in contents)
    assert any("摘要：读取任务未完成" in content for content in contents)
    assert not any("第1轮问题" in content for content in contents)
    assert any("第2轮问题" in content for content in contents)
    tool_call_messages = [
        message
        for message in seen
        if isinstance(message, AIMessage)
        and any(call["id"] == "call_unfinished" for call in message.tool_calls)
    ]
    assert len(tool_call_messages) == 1
    assert tool_call_messages[0].tool_calls[0]["name"] == "read_file"


def _append_turns_from(session: Session, start: int, end: int) -> None:
    for index in range(start, end + 1):
        session.append_user_message(f"第{index}轮问题")
        session.append_assistant_message(f"第{index}轮回答")


def test_auto_compaction_triggers_at_seventy_percent_and_keeps_last_six_turns(
    home_dir: Path, workdir: Path
) -> None:
    config = Config.model_validate({"model": {"context_window": 100}})
    fake = ScriptedChatModel(
        script=[AIMessage(content="自动摘要内容"), AIMessage(content="第八轮回答")]
    )
    runtime, session = _make_runtime(workdir, fake, config=config)
    _append_turns(session, 7, last_usage={"input": 60, "output": 10})

    events = list(runtime.run_turn("第8轮问题"))

    assert events[-1].type == "turn_end"
    assert "".join(event.text or "" for event in events if event.type == "text_delta") == (
        "第八轮回答"
    )
    summary_records = [record for record in session.records if isinstance(record, SummaryRecord)]
    assert len(summary_records) == 1
    assert summary_records[0].content == "自动摘要内容"
    lines = session.path.read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[-2])["type"] == "summary"

    seen = fake.seen_messages[-1]
    contents = [str(message.content) for message in seen]
    assert any("自动摘要内容" in content for content in contents)
    assert not any("第1轮问题" in content for content in contents)
    assert not any("第2轮问题" in content for content in contents)
    for index in range(3, 9):
        assert any(f"第{index}轮问题" in content for content in contents)
    human_messages = [message for message in seen if isinstance(message, HumanMessage)]
    assert len(human_messages) == 1 + 6


def test_should_auto_compact_uses_seventy_percent_threshold() -> None:
    assert should_auto_compact(70, 100) is True
    assert should_auto_compact(71, 100) is True
    assert should_auto_compact(69, 100) is False


def test_auto_compaction_skips_when_below_threshold(home_dir: Path, workdir: Path) -> None:
    config = Config.model_validate({"model": {"context_window": 1000}})
    fake = ScriptedChatModel(script=[AIMessage(content="正常回答")])
    runtime, session = _make_runtime(workdir, fake, config=config)
    _append_turns(session, 7, last_usage={"input": 60, "output": 10})

    list(runtime.run_turn("第八轮问题"))

    assert not any(isinstance(record, SummaryRecord) for record in session.records)


def test_compact_is_noop_with_six_or_fewer_turns(home_dir: Path, workdir: Path) -> None:
    fake = ScriptedChatModel(script=[])
    runtime, session = _make_runtime(workdir, fake)
    _append_turns(session, 6)

    assert runtime.compact() is None
    assert not any(isinstance(record, SummaryRecord) for record in session.records)


def test_repl_compact_command_triggers_manual_compaction_and_reports(
    home_dir: Path, workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = ScriptedChatModel(script=[AIMessage(content="手动摘要内容")])
    runtime, session = _make_runtime(workdir, fake)
    _append_turns(session, 7)

    run_repl(runtime, TextRenderer(), _input_fn(["/compact", "/exit"]), project_trust=None)

    captured = capsys.readouterr()
    assert "已压缩早期对话" in captured.out
    assert "手动摘要内容" in captured.out
    summary_records = [record for record in session.records if isinstance(record, SummaryRecord)]
    assert len(summary_records) == 1
    assert summary_records[0].content == "手动摘要内容"


def test_repl_compact_reports_noop_when_too_short(
    home_dir: Path, workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = ScriptedChatModel(script=[])
    runtime, session = _make_runtime(workdir, fake)
    _append_turns(session, 6)

    run_repl(runtime, TextRenderer(), _input_fn(["/compact", "/exit"]), project_trust=None)

    captured = capsys.readouterr()
    assert "无需压缩" in captured.out
    assert not any(isinstance(record, SummaryRecord) for record in session.records)


def test_manual_compaction_summary_reaches_model_on_next_turn(
    home_dir: Path, workdir: Path
) -> None:
    fake = ScriptedChatModel(
        script=[AIMessage(content="手动摘要内容"), AIMessage(content="新回答")]
    )
    runtime, session = _make_runtime(workdir, fake)
    _append_turns(session, 7)

    result = runtime.compact()
    assert result is not None
    list(runtime.run_turn("新问题"))

    seen = fake.seen_messages[-1]
    contents = [str(message.content) for message in seen]
    assert any(SUMMARY_PREFIX in content and "手动摘要内容" in content for content in contents)
    assert not any("第1轮问题" in content for content in contents)
    assert any("第2轮问题" in content for content in contents)
    assert any("新问题" in content for content in contents)
    last_assistant = [
        record for record in session.records if isinstance(record, AssistantMessageRecord)
    ][-1]
    assert last_assistant.content == "新回答"


def test_compact_archives_early_tool_results_and_later_reads_them(
    home_dir: Path, workdir: Path
) -> None:
    fake = ScriptedChatModel(script=[AIMessage(content="摘要：已读取 README")])
    runtime, session = _make_runtime(workdir, fake)
    session.append_user_message("第1轮问题")
    session.append_tool_call(
        call_id="call_1",
        name="read_file",
        args={"file_path": "README.md"},
        risk="readonly",
    )
    session.append_tool_result(
        call_id="call_1",
        name="read_file",
        ok=True,
        content="完整文件内容\n",
    )
    session.append_assistant_message("第1轮回答")
    _append_turns_from(session, 2, 7)

    result = runtime.compact()

    assert result is not None
    archive = session_tmp_dir(session.meta.id) / "tool_results" / "0001-call_1.txt"
    assert archive.is_file()
    assert archive.read_text(encoding="utf-8") == "完整文件内容\n"
    assert TOOL_RESULT_INDEX_HEADER in result.content
    assert str(archive) in result.content
    assert "[1] read_file（成功）" in result.content
    summary_record = session.records[-1]
    assert isinstance(summary_record, SummaryRecord)
    assert str(archive) in summary_record.content

    fake.script.extend(
        [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "read_file",
                        "args": {"file_path": str(archive)},
                        "id": "call_read_archive",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content="已读取归档结果"),
        ]
    )
    list(runtime.run_turn("根据之前的文件内容继续"))

    seen = fake.seen_messages[-1]
    tool_messages = [message for message in seen if isinstance(message, ToolMessage)]
    assert len(tool_messages) == 1
    assert "完整文件内容" in str(tool_messages[0].content)
