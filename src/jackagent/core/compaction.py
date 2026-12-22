from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig

from jackagent.core.session import (
    ApprovalRecord,
    AssistantMessageRecord,
    MemoryRecallRecord,
    MemoryRetainRecord,
    SessionRecord,
    SummaryRecord,
    ToolCallRecord,
    ToolResultRecord,
    UserMessageRecord,
)

COMPACTION_THRESHOLD_RATIO = 0.7
RETAINED_TURNS = 6
SUMMARY_PREFIX = "【早期对话摘要】"
TOOL_RESULT_INDEX_HEADER = "【早期工具结果索引】"
SUMMARY_PROMPT = (
    "请将以下早期对话压缩为简洁的中文摘要。"
    "摘要需要保留：用户目标、关键事实、已做决定、涉及的文件路径、未完成的工作。"
    "只输出摘要正文，不要输出其他说明。"
)


@dataclass(frozen=True)
class ArchivedToolResult:
    index: int
    record: ToolResultRecord


@dataclass(frozen=True)
class CompactionPlan:
    cutoff: int
    conversation_text: str
    replaced_until: str
    replaced_count: int
    unfinished_calls: tuple[ToolCallRecord, ...]
    tool_results: tuple[ArchivedToolResult, ...]
    previous_index: str | None


@dataclass(frozen=True)
class CompactionResult:
    content: str
    replaced_until: str
    replaced_count: int

    @property
    def summary(self) -> str:
        return self.content


def find_compaction_cutoff(records: Sequence[SessionRecord]) -> int | None:
    user_indices = [
        index for index, record in enumerate(records) if isinstance(record, UserMessageRecord)
    ]
    if len(user_indices) <= RETAINED_TURNS:
        return None
    return user_indices[-RETAINED_TURNS]


def build_compaction_plan(records: Sequence[SessionRecord]) -> CompactionPlan | None:
    cutoff = find_compaction_cutoff(records)
    if cutoff is None:
        return None
    result_ids = {record.call_id for record in records if isinstance(record, ToolResultRecord)}
    unfinished = tuple(
        record
        for record in records[:cutoff]
        if isinstance(record, ToolCallRecord) and record.call_id not in result_ids
    )
    lines: list[str] = []
    archived: list[ArchivedToolResult] = []
    previous_summary = _latest_summary_record(records)
    result_ordinals = {
        index: ordinal
        for ordinal, index in enumerate(
            (index for index, record in enumerate(records) if isinstance(record, ToolResultRecord)),
            start=1,
        )
    }
    for index, record in enumerate(records[:cutoff]):
        if isinstance(
            record,
            SummaryRecord | MemoryRecallRecord | MemoryRetainRecord | ApprovalRecord,
        ):
            continue
        if previous_summary is not None and record.ts <= previous_summary.replaced_until:
            continue
        if isinstance(record, ToolCallRecord) and record.call_id not in result_ids:
            continue
        rendered = _render_record(record)
        if rendered:
            lines.append(rendered)
        if isinstance(record, ToolResultRecord):
            archived.append(ArchivedToolResult(result_ordinals[index], record))
    sections: list[str] = []
    previous_index: str | None = None
    if previous_summary is not None:
        previous_text, previous_index = split_tool_result_index(previous_summary.content)
        if previous_text:
            sections.append(f"此前的对话摘要：\n{previous_text}")
    if lines:
        sections.append("早期对话记录：\n" + "\n".join(lines))
    return CompactionPlan(
        cutoff=cutoff,
        conversation_text="\n\n".join(sections),
        replaced_until=records[cutoff - 1].ts,
        replaced_count=cutoff,
        unfinished_calls=unfinished,
        tool_results=tuple(archived),
        previous_index=previous_index,
    )


def format_tool_result_index(entries: Sequence[tuple[ArchivedToolResult, Path]]) -> str:
    if not entries:
        return ""
    lines = [TOOL_RESULT_INDEX_HEADER, "以下早期工具结果已归档，可用 read_file 按需查看："]
    for entry, path in entries:
        record = entry.record
        status = "成功" if record.ok else "失败"
        preview = " ".join(record.summary.split())[:80]
        suffix = f"：{preview}" if preview else ""
        lines.append(f"[{entry.index}] {record.name}（{status}） {path}{suffix}")
    return "\n".join(lines)


def merge_tool_result_index(previous: str | None, current: str) -> str:
    if not previous:
        return current
    if not current:
        return previous
    current_lines = current.splitlines()
    return "\n".join([*previous.splitlines(), *current_lines[2:]])


def split_tool_result_index(content: str) -> tuple[str, str | None]:
    marker = f"\n\n{TOOL_RESULT_INDEX_HEADER}"
    index = content.find(marker)
    if index != -1:
        return content[:index], content[index + 2 :]
    if content.startswith(TOOL_RESULT_INDEX_HEADER):
        return "", content
    return content, None


def summarize_records(
    model: BaseChatModel,
    text: str,
    *,
    config: RunnableConfig | None = None,
) -> str:
    prompt = f"{SUMMARY_PROMPT}\n\n{text}"
    response = model.invoke([HumanMessage(content=prompt)], config=config)
    return _extract_text(response.content).strip()


def estimate_tokens(records: Sequence[SessionRecord], new_user_text: str = "") -> int:
    latest_summary = _latest_summary_record(records)
    last_assistant = next(
        (record for record in reversed(records) if isinstance(record, AssistantMessageRecord)),
        None,
    )
    if (
        last_assistant is not None
        and last_assistant.usage is not None
        and (latest_summary is None or last_assistant.ts > latest_summary.ts)
    ):
        total = last_assistant.usage.get("input", 0) + last_assistant.usage.get("output", 0)
        return total + _ceil_div(len(new_user_text), 4)
    chars = _history_chars(records)
    if new_user_text and not _ends_with_user_message(records, new_user_text):
        chars += len(new_user_text)
    return _ceil_div(chars, 4)


def should_auto_compact(estimate: int, context_window: int) -> bool:
    return estimate * 10 >= context_window * 7


def _latest_summary_record(records: Sequence[SessionRecord]) -> SummaryRecord | None:
    for record in reversed(records):
        if isinstance(record, SummaryRecord):
            return record
    return None


def _render_record(record: SessionRecord) -> str | None:
    if isinstance(record, UserMessageRecord):
        return f"用户：{record.content}"
    if isinstance(record, AssistantMessageRecord):
        return f"助手：{record.content}"
    if isinstance(record, ToolCallRecord):
        args = json.dumps(record.args, ensure_ascii=False, sort_keys=True)
        return f"工具调用 {record.name}：{args}"
    if isinstance(record, ToolResultRecord):
        status = "成功" if record.ok else "失败"
        return f"工具结果 {record.name}（{status}）：{record.content}"
    return None


def _history_chars(records: Sequence[SessionRecord]) -> int:
    latest_summary = _latest_summary_record(records)
    chars = 0
    if latest_summary is not None:
        chars += len(SUMMARY_PREFIX) + 1 + len(latest_summary.content)
    for record in records:
        if isinstance(record, SummaryRecord):
            continue
        if latest_summary is not None and record.ts <= latest_summary.replaced_until:
            continue
        if isinstance(record, UserMessageRecord | AssistantMessageRecord | ToolResultRecord):
            chars += len(record.content)
    return chars


def _ends_with_user_message(records: Sequence[SessionRecord], text: str) -> bool:
    if not records:
        return False
    last = records[-1]
    return isinstance(last, UserMessageRecord) and last.content == text


def _ceil_div(value: int, divisor: int) -> int:
    return (value + divisor - 1) // divisor


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, Mapping) and block.get("type") == "text":
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    return ""
