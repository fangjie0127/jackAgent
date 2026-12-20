from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    AnyMessage,
    BaseMessage,
    HumanMessage,
    ToolCall,
    ToolMessage,
)
from langchain_core.tools import BaseTool

from jackagent.config import Config
from jackagent.core.agent import AgentGraph, build_agent
from jackagent.core.events import Event, EventFactory
from jackagent.core.memory import MemoryService, compose_user_content
from jackagent.core.model import ModelError, classify_model_error
from jackagent.core.session import (
    AssistantMessageRecord,
    MemoryRecallRecord,
    MemoryRetainRecord,
    Session,
    SessionRecord,
    ToolCallRecord,
    ToolResultRecord,
    UserMessageRecord,
)
from jackagent.tools.ask_user import create_ask_user_tool
from jackagent.tools.memory import create_memory_tools

TOOL_RISK_READONLY = "readonly"


def history_from_records(records: Sequence[SessionRecord]) -> list[AnyMessage]:
    messages: list[AnyMessage] = []
    pending_calls: list[ToolCallRecord] = []
    pending_results: list[ToolResultRecord] = []

    def flush_calls() -> None:
        if not pending_calls:
            return
        tool_calls: list[ToolCall] = [
            {
                "name": record.name,
                "args": record.args,
                "id": record.call_id,
                "type": "tool_call",
            }
            for record in pending_calls
        ]
        messages.append(AIMessage(content="", tool_calls=tool_calls))
        pending_calls.clear()

    def flush_results() -> None:
        for record in pending_results:
            status: Literal["success", "error"] = "success" if record.ok else "error"
            messages.append(
                ToolMessage(
                    content=record.content,
                    name=record.name,
                    tool_call_id=record.call_id,
                    status=status,
                )
            )
        pending_results.clear()

    for record in records:
        if isinstance(record, UserMessageRecord):
            flush_calls()
            flush_results()
            messages.append(HumanMessage(content=record.content))
        elif isinstance(record, AssistantMessageRecord):
            flush_calls()
            flush_results()
            messages.append(AIMessage(content=record.content))
        elif isinstance(record, ToolCallRecord):
            flush_results()
            pending_calls.append(record)
        elif isinstance(record, ToolResultRecord):
            flush_calls()
            pending_results.append(record)
        elif isinstance(record, MemoryRecallRecord | MemoryRetainRecord):
            continue
    flush_calls()
    flush_results()
    return messages


@dataclass
class _TurnState:
    messages: list[AnyMessage] = field(default_factory=list)
    text: str = ""
    deltas_since_model_update: int = 0
    usage_input: int = 0
    usage_output: int = 0
    has_usage: bool = False
    tool_started: dict[str, float] = field(default_factory=dict)
    call_counter: int = 0


class SessionRuntime:
    def __init__(
        self,
        *,
        config: Config,
        session: Session,
        model_name: str,
        model_factory: Callable[[str], BaseChatModel],
        ask: Callable[[str, list[str] | None], str],
        memory: MemoryService | None,
    ) -> None:
        self._config = config
        self._session = session
        self._model_name = model_name
        self._model_factory = model_factory
        self._ask = ask
        self._memory = memory
        self._events = EventFactory(session.meta.id)
        self._history = history_from_records(session.records)
        self._agent = self._build_agent()

    @property
    def session(self) -> Session:
        return self._session

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def workspace(self) -> Path:
        return Path(self._session.meta.cwd)

    def set_model(self, model_name: str) -> None:
        self._model_name = model_name
        self._agent = self._build_agent()

    def switch_session(self, session: Session) -> None:
        self._session = session
        self._model_name = session.meta.model
        self._events = EventFactory(session.meta.id)
        self._history = history_from_records(session.records)
        if self._memory is not None:
            self._memory.rebind(self.workspace)
        self._agent = self._build_agent()

    def run_turn(self, user_text: str) -> Iterator[Event]:
        self._session.append_user_message(user_text)
        self._history.append(HumanMessage(content=user_text))
        memory_block = self._recall_block(user_text)
        state = _TurnState()
        try:
            stream = self._agent.stream(
                {"messages": self._messages_for_model(user_text, memory_block)},
                stream_mode=["messages", "updates"],
            )
            for mode, chunk in stream:
                if mode == "messages":
                    event = self._on_messages_chunk(chunk, state)
                    if event is not None:
                        yield event
                elif mode == "updates":
                    yield from self._on_updates(chunk, state)
        except Exception as exc:
            model_error = (
                exc
                if isinstance(exc, ModelError)
                else classify_model_error(exc, self._config.model.api_key_env)
            )
            self._history.extend(state.messages)
            yield self._events.error(model_error.code, model_error.message)
            if model_error is exc:
                raise
            raise model_error from exc
        self._history.extend(state.messages)
        usage = (
            {"input": state.usage_input, "output": state.usage_output} if state.has_usage else None
        )
        assistant_text = _last_assistant_text(state)
        self._session.append_assistant_message(assistant_text, usage)
        yield self._events.turn_end(usage)
        self._retain_turn(user_text, assistant_text)

    def _recall_block(self, user_text: str) -> str:
        if self._memory is None or not self._config.memory.auto_recall:
            return ""
        recall = self._memory.recall(user_text)
        if recall is None:
            return ""
        self._session.append_memory_recall(
            bank=recall.bank,
            query=user_text,
            hits=recall.hits,
            injected_chars=recall.injected_chars,
        )
        return recall.block

    def _messages_for_model(self, user_text: str, memory_block: str) -> list[AnyMessage]:
        messages = list(self._history)
        if memory_block:
            messages[-1] = HumanMessage(content=compose_user_content(user_text, memory_block))
        return messages

    def _retain_turn(self, user_text: str, assistant_text: str) -> None:
        if self._memory is None or not self._config.memory.auto_retain:
            return
        retained = self._memory.retain_turn(user_text, assistant_text)
        if retained is None:
            return
        self._session.append_memory_retain(
            bank=retained.bank,
            chars=retained.chars,
            operation_id=retained.operation_id,
        )

    def _build_agent(self) -> AgentGraph:
        model = self._model_factory(self._model_name)
        ask_user_tool = create_ask_user_tool(self._ask)
        memory_tools: list[BaseTool] = (
            [] if self._memory is None else create_memory_tools(self._memory)
        )
        return build_agent(
            self._config,
            model,
            self.workspace,
            ask_user_tool,
            memory_tools,
        )

    def _on_messages_chunk(self, chunk: Any, state: _TurnState) -> Event | None:
        message, metadata = chunk
        if not isinstance(metadata, Mapping) or metadata.get("langgraph_node") != "model":
            return None
        if not isinstance(message, AIMessageChunk):
            return None
        text = _extract_text(message.content)
        if not text:
            return None
        state.text += text
        state.deltas_since_model_update += 1
        return self._events.text_delta(text)

    def _on_updates(self, chunk: Any, state: _TurnState) -> Iterator[Event]:
        if not isinstance(chunk, Mapping):
            return
        model_update = chunk.get("model")
        if isinstance(model_update, Mapping):
            for message in _messages_from_update(model_update):
                if not isinstance(message, AIMessage):
                    continue
                state.messages.append(message)
                _collect_usage(message, state)
                text = _extract_text(message.content)
                if text and state.deltas_since_model_update == 0:
                    state.text += text
                    yield self._events.text_delta(text)
                state.deltas_since_model_update = 0
                for call in message.tool_calls:
                    yield self._start_tool_call(call, state)
        tools_update = chunk.get("tools")
        if isinstance(tools_update, Mapping):
            for message in _messages_from_update(tools_update):
                if not isinstance(message, ToolMessage):
                    continue
                state.messages.append(message)
                yield self._finish_tool_call(message, state)

    def _start_tool_call(self, call: ToolCall, state: _TurnState) -> Event:
        raw_id = call.get("id")
        if isinstance(raw_id, str) and raw_id:
            call_id = raw_id
        else:
            state.call_counter += 1
            call_id = f"call-{state.call_counter}"
        raw_name = call.get("name")
        tool = raw_name if isinstance(raw_name, str) else ""
        raw_args = call.get("args")
        args: dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}
        state.tool_started[call_id] = time.monotonic()
        self._session.append_tool_call(
            call_id=call_id,
            name=tool,
            args=args,
            risk=TOOL_RISK_READONLY,
        )
        return self._events.tool_call_start(
            call_id=call_id,
            tool=tool,
            args=args,
            risk=TOOL_RISK_READONLY,
        )

    def _finish_tool_call(self, message: ToolMessage, state: _TurnState) -> Event:
        call_id = message.tool_call_id
        started = state.tool_started.pop(call_id, None)
        duration_ms = int((time.monotonic() - started) * 1000) if started is not None else 0
        tool = message.name or ""
        content = _extract_text(message.content)
        ok = message.status != "error"
        self._session.append_tool_result(call_id=call_id, name=tool, ok=ok, content=content)
        return self._events.tool_call_end(
            call_id=call_id,
            tool=tool,
            ok=ok,
            text=content,
            duration_ms=duration_ms,
        )


def _messages_from_update(update: Mapping[str, Any]) -> list[BaseMessage]:
    raw = update.get("messages")
    if not isinstance(raw, list):
        return []
    return [message for message in raw if isinstance(message, BaseMessage)]


def _collect_usage(message: AIMessage, state: _TurnState) -> None:
    usage = message.usage_metadata
    if not usage:
        return
    state.has_usage = True
    state.usage_input += usage.get("input_tokens", 0)
    state.usage_output += usage.get("output_tokens", 0)


def _last_assistant_text(state: _TurnState) -> str:
    for message in reversed(state.messages):
        if isinstance(message, AIMessage):
            text = _extract_text(message.content)
            if text:
                return text
            break
    return state.text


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
