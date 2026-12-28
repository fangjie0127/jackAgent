from __future__ import annotations

import json
import sys
import time
from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

from langchain_core.callbacks import BaseCallbackHandler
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
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from jackagent.config import (
    Config,
    ModelConfig,
    ModelOption,
    list_model_options,
    model_config_with_name,
)
from jackagent.core.agent import SYSTEM_PROMPT, AgentGraph, build_agent
from jackagent.core.compaction import (
    SUMMARY_PREFIX,
    CompactionPlan,
    CompactionResult,
    build_compaction_plan,
    estimate_tokens,
    format_tool_result_index,
    merge_tool_result_index,
    should_auto_compact,
    summarize_records,
)
from jackagent.core.context import build_system_prompt, load_project_context
from jackagent.core.events import Event, EventFactory
from jackagent.core.memory import MemoryService, compose_user_content
from jackagent.core.model import ModelError, classify_model_error
from jackagent.core.observability import (
    LangfuseReporter,
    TraceCallbackHandler,
    TraceRecorder,
)
from jackagent.core.session import (
    ApprovalRecord,
    AssistantMessageRecord,
    MemoryRecallRecord,
    MemoryRetainRecord,
    Session,
    SessionRecord,
    SessionStore,
    SummaryRecord,
    ToolCallRecord,
    ToolResultRecord,
    UserMessageRecord,
    save_tool_result_archive,
    session_tmp_dir,
)
from jackagent.core.skills import (
    CustomSkills,
    Mode,
    SkillName,
    SkillsMetadataCache,
    discover_custom_skills,
    load_skill_prompt,
    resolve_skill,
)
from jackagent.mcp import McpManager, McpToolSpec, McpToolsProvider
from jackagent.security.paths import WorkspaceBoundary
from jackagent.security.policy import (
    MAX_CONSECUTIVE_REJECTIONS,
    REJECTION_STOP_MESSAGE,
    ApprovalAction,
    ApprovalCallback,
    ApprovalChoice,
    ApprovalError,
    ApprovalPolicy,
    ApprovalPolicyEngine,
    ApprovalRequest,
    RememberedApprovals,
    describe_tool_call,
    non_interactive_approval,
    rejection_message,
)
from jackagent.tools import office as office_tools_module
from jackagent.tools.ask_user import create_ask_user_tool
from jackagent.tools.image import ImageSettings, create_image_tools
from jackagent.tools.memory import (
    MEMORY_UNAVAILABLE_ERROR,
    create_memory_tools,
    reflect_payload_is_failed,
)
from jackagent.tools.registry import RiskLevel, ToolRegistry
from jackagent.tools.shell import ShellSettings, create_run_shell_tool
from jackagent.tools.web import (
    create_web_tools,
    web_settings_from_config,
    web_tools_available,
)

MEMORY_RECALL_DEGRADED = "memory_recall_degraded"
MEMORY_REFLECT_DEGRADED = "memory_reflect_degraded"
MEMORY_RETAIN_DEGRADED = "memory_retain_degraded"
MEMORY_UNAVAILABLE_MESSAGE = MEMORY_UNAVAILABLE_ERROR


def history_from_records(records: Sequence[SessionRecord]) -> list[AnyMessage]:
    summary = _latest_summary(records)
    if summary is None:
        effective_records: list[SessionRecord] = list(records)
        messages: list[AnyMessage] = []
    else:
        result_ids = {record.call_id for record in records if isinstance(record, ToolResultRecord)}
        preserved = [
            record
            for record in records
            if isinstance(record, ToolCallRecord)
            and record.ts <= summary.replaced_until
            and record.call_id not in result_ids
        ]
        kept = [
            record
            for record in records
            if not isinstance(record, SummaryRecord) and record.ts > summary.replaced_until
        ]
        effective_records = [*preserved, *kept]
        messages = [HumanMessage(content=f"{SUMMARY_PREFIX}\n{summary.content}")]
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

    for record in effective_records:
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
        elif isinstance(
            record,
            MemoryRecallRecord | MemoryRetainRecord | ApprovalRecord | SummaryRecord,
        ):
            continue
    flush_calls()
    flush_results()
    return messages


def _latest_summary(records: Sequence[SessionRecord]) -> SummaryRecord | None:
    for record in reversed(records):
        if isinstance(record, SummaryRecord):
            return record
    return None


@dataclass
class _PendingCall:
    call_id: str
    tool: str
    args: dict[str, Any]
    claimed: bool = False
    agent: str | None = None
    parent_call_id: str | None = None


@dataclass(frozen=True)
class _SubagentRef:
    name: str
    parent_call_id: str | None = None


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
    pending_calls: list[_PendingCall] = field(default_factory=list)
    pending_remember: list[tuple[RiskLevel, str, dict[str, Any]]] = field(default_factory=list)
    decisions: dict[str, str] = field(default_factory=dict)
    consecutive_rejections: int = 0
    stop_requested: bool = False
    subagents: dict[tuple[str, ...], _SubagentRef] = field(default_factory=dict)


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
        approve: ApprovalCallback | None = None,
        trace_enabled: bool = True,
        mcp: McpToolsProvider | None = None,
        warn: Callable[[str], None] | None = None,
        model_builder: Callable[[ModelConfig, str], BaseChatModel] | None = None,
    ) -> None:
        self._config = config
        self._session = session
        self._model_name = model_name
        self._model_config = model_config_with_name(config.model, model_name)
        self._model_factory = model_factory
        self._model_builder = model_builder
        self._ask = ask
        self._memory = memory
        self._approve = non_interactive_approval if approve is None else approve
        self._warn = _stderr_warn if warn is None else warn
        self._custom_skills: CustomSkills = discover_custom_skills()
        self._boundary = self._build_boundary()
        self._policy_engine = ApprovalPolicyEngine(
            ApprovalPolicy(config.agent.approval),
            RememberedApprovals(self._boundary),
            self._boundary,
        )
        self._mcp: McpToolsProvider = McpManager(config, self.workspace) if mcp is None else mcp
        self._mcp_tools: list[McpToolSpec] = self._mcp.load_tools()
        self._registry = self._resolve_registry()
        self._mode = Mode(config.agent.mode)
        self._active_skill = resolve_skill(self._mode, "")
        self._tracer = TraceRecorder(config.observability, enabled=trace_enabled)
        self._trace_handler = TraceCallbackHandler(
            self._tracer,
            model_name=lambda: self._model_name,
        )
        self._tracer.bind_session(session.meta.id)
        self._record_session_span()
        self._checkpointer = InMemorySaver()
        self._events = EventFactory(session.meta.id)
        self._history = history_from_records(session.records)
        self._context = load_project_context(self.workspace)
        for warning in self._custom_skills.warnings:
            self._warn(warning)
        self._skills_cache = SkillsMetadataCache()
        self._model: BaseChatModel
        self._agent = self._build_agent()
        self._langfuse = LangfuseReporter(config.observability, enabled=trace_enabled)

    def close(self) -> None:
        self._langfuse.close()
        self._mcp.close()

    def _build_boundary(self) -> WorkspaceBoundary:
        readonly_dirs: list[Path] = [session_tmp_dir(self._session.meta.id)]
        if self._custom_skills.source is not None:
            readonly_dirs.append(self._custom_skills.source)
        return WorkspaceBoundary.from_paths(
            self.workspace,
            self._session.meta.workspace_extra_dirs,
            readonly_dirs=readonly_dirs,
        )

    def _resolve_registry(self) -> ToolRegistry:
        effective_config = self._config.model_copy(update={"model": self._model_config})
        return ToolRegistry.resolve(
            effective_config,
            memory_available=self._memory is not None,
            office_available=(
                "office" in self._config.tools.enabled
                and office_tools_module.office_tools_available(
                    self._config.tools.shell_env_passthrough
                )
            ),
            mcp_tools=[spec.meta for spec in self._mcp_tools],
            web_available=web_tools_available(self._config),
        )

    def _callbacks(self) -> list[BaseCallbackHandler]:
        callbacks: list[BaseCallbackHandler] = [self._trace_handler]
        if self._langfuse.handler is not None:
            callbacks.append(self._langfuse.handler)
        return callbacks

    def _run_metadata(self) -> dict[str, Any]:
        metadata: dict[str, Any] = {
            "model": self._model_name,
            "mode": self._mode.value,
            "approval_policy": self._policy_engine.policy.value,
        }
        if self._memory is not None:
            metadata["memory_bank"] = self._memory.bank_id
        if self._langfuse.handler is not None:
            metadata["langfuse_session_id"] = self._session.meta.id
        return metadata

    @property
    def session(self) -> Session:
        return self._session

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def model_config(self) -> ModelConfig:
        return self._model_config

    def model_options(self) -> list[ModelOption]:
        return list_model_options(self._config.model, self._model_config)

    @property
    def mode(self) -> Mode:
        return self._mode

    @property
    def active_skill(self) -> SkillName:
        return self._active_skill

    @property
    def approval_policy(self) -> ApprovalPolicy:
        return self._policy_engine.policy

    @property
    def workspace(self) -> Path:
        return Path(self._session.meta.cwd)

    @property
    def registry(self) -> ToolRegistry:
        return self._registry

    @property
    def boundary(self) -> WorkspaceBoundary:
        return self._boundary

    def set_model(self, model_name: str) -> None:
        self._model_config = model_config_with_name(self._model_config, model_name)
        self._model_name = model_name
        self._agent = self._build_agent()

    def switch_model(self, model_config: ModelConfig) -> None:
        model_name = model_config.name
        model = self._create_model(model_config, model_name)
        self._apply_model_config(model_config)
        self._model_name = model_name
        self._agent = self._build_agent(model)

    def _apply_model_config(self, model_config: ModelConfig) -> None:
        vision_changed = model_config.supports_vision != self._model_config.supports_vision
        self._model_config = model_config
        if vision_changed:
            self._registry = self._resolve_registry()

    def set_mode(self, mode: Mode) -> None:
        self._mode = mode
        self._switch_skill(resolve_skill(mode, ""))

    def _switch_skill(self, skill: SkillName) -> None:
        if skill == self._active_skill:
            return
        self._active_skill = skill
        self._agent = self._build_agent()

    def _apply_skill_for_text(self, user_text: str) -> None:
        if self._mode != Mode.AUTO:
            return
        self._switch_skill(resolve_skill(self._mode, user_text))

    def switch_session(self, session: Session) -> None:
        previous_workspace = self.workspace.resolve()
        previous_vision = self._model_config.supports_vision
        self._session = session
        self._model_name = session.meta.model
        self._model_config = model_config_with_name(self._config.model, session.meta.model)
        self._events = EventFactory(session.meta.id)
        self._history = history_from_records(session.records)
        # Why: boundary 取决于会话的工作区、额外目录与临时目录，换会话后必须重算并同步给审批引擎，
        # 否则路径判定、记住的范围与子 Agent 中间件仍指向旧会话。
        self._boundary = self._build_boundary()
        self._policy_engine.rebind(self._boundary)
        if self._memory is not None:
            self._memory.rebind(self.workspace)
        if self.workspace.resolve() != previous_workspace:
            self._mcp.close()
            self._mcp = McpManager(self._config, self.workspace)
            self._mcp_tools = self._mcp.load_tools()
            self._registry = self._resolve_registry()
        elif self._model_config.supports_vision != previous_vision:
            self._registry = self._resolve_registry()
        self._context = load_project_context(self.workspace)
        self._tracer.bind_session(session.meta.id)
        self._record_session_span()
        self._agent = self._build_agent()

    def _record_session_span(self) -> None:
        fields: dict[str, Any] = {
            "model": self._model_name,
            "mode": self._mode.value,
            "approval_policy": self._policy_engine.policy.value,
        }
        if self._memory is not None:
            fields["memory_bank"] = self._memory.bank_id
        self._tracer.record("session", **fields)

    def clear_session(self) -> Session:
        previous = self._session.meta
        new_session = SessionStore().create(
            cwd=Path(previous.cwd),
            workspace_extra_dirs=previous.workspace_extra_dirs,
            model=self._config.model.name,
        )
        self.switch_session(new_session)
        return new_session

    def run_turn(self, user_text: str) -> Iterator[Event]:
        started = time.monotonic()
        self._tracer.start_turn()
        self._session.append_user_message(user_text)
        self._history.append(HumanMessage(content=user_text))
        state = _TurnState()
        thread_id = self._session.meta.id
        run_config: RunnableConfig = {
            "configurable": {"thread_id": thread_id},
            "callbacks": self._callbacks(),
            "metadata": self._run_metadata(),
        }
        try:
            self._apply_skill_for_text(user_text)
            self._checkpointer.delete_thread(thread_id)
            self._auto_compact(user_text)
            memory_block, recall_warning = self._recall_block(user_text)
            if recall_warning is not None:
                yield recall_warning
            stream = self._agent.stream(
                {"messages": self._messages_for_model(user_text, memory_block)},
                stream_mode=["messages", "updates"],
                config=run_config,
                subgraphs=True,
            )
            yield from self._run_stream(stream, state, run_config)
        except ApprovalError as exc:
            self._history.extend(state.messages)
            self._record_turn_span(state, started, ok=False, error_code=exc.code)
            yield self._events.error(exc.code, exc.message)
            raise
        except Exception as exc:
            model_error = (
                exc
                if isinstance(exc, ModelError)
                else classify_model_error(exc, self._model_config.api_key_env)
            )
            self._history.extend(state.messages)
            self._record_turn_span(state, started, ok=False, error_code=model_error.code)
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
        self._record_turn_span(state, started, ok=True, error_code=None)
        yield self._events.turn_end(usage)
        retain_warning = self._retain_turn(user_text, assistant_text)
        if retain_warning is not None:
            yield retain_warning

    def _record_turn_span(
        self,
        state: _TurnState,
        started: float,
        *,
        ok: bool,
        error_code: str | None,
    ) -> None:
        fields: dict[str, Any] = {
            "model": self._model_name,
            "mode": self._mode.value,
            "approval_policy": self._policy_engine.policy.value,
            "duration_ms": _elapsed_ms(started),
            "ok": ok,
        }
        if self._memory is not None:
            fields["memory_bank"] = self._memory.bank_id
        if state.has_usage:
            fields["input_tokens"] = state.usage_input
            fields["output_tokens"] = state.usage_output
        if error_code is not None:
            fields["error_code"] = error_code
        self._tracer.record("turn", **fields)

    def compact(self) -> CompactionResult | None:
        return self._compact("manual")

    def _compact(self, trigger: Literal["manual", "auto"]) -> CompactionResult | None:
        plan = build_compaction_plan(self._session.records)
        if plan is None:
            return None
        started = time.monotonic()
        try:
            summary = summarize_records(
                self._model,
                plan.conversation_text,
                config={"callbacks": self._callbacks(), "metadata": self._run_metadata()},
            )
        except ModelError as exc:
            self._record_compaction_span(plan, trigger, started, error_code=exc.code)
            raise
        except Exception as exc:
            model_error = classify_model_error(exc, self._model_config.api_key_env)
            self._record_compaction_span(plan, trigger, started, error_code=model_error.code)
            raise model_error from exc
        archived = [
            (
                entry,
                save_tool_result_archive(
                    self._session.meta.id,
                    entry.index,
                    entry.record.call_id,
                    entry.record.content,
                ),
            )
            for entry in plan.tool_results
        ]
        index_text = merge_tool_result_index(
            plan.previous_index,
            format_tool_result_index(archived),
        )
        if index_text:
            summary = f"{summary}\n\n{index_text}" if summary else index_text
        self._session.append_summary(content=summary, replaced_until=plan.replaced_until)
        self._history = history_from_records(self._session.records)
        self._record_compaction_span(plan, trigger, started, summary_chars=len(summary))
        return CompactionResult(
            content=summary,
            replaced_until=plan.replaced_until,
            replaced_count=plan.replaced_count,
        )

    def _record_compaction_span(
        self,
        plan: CompactionPlan,
        trigger: Literal["manual", "auto"],
        started: float,
        *,
        summary_chars: int | None = None,
        error_code: str | None = None,
    ) -> None:
        fields: dict[str, Any] = {
            "trigger": trigger,
            "replaced_count": plan.replaced_count,
            "replaced_until": plan.replaced_until,
            "duration_ms": _elapsed_ms(started),
            "ok": error_code is None,
        }
        if summary_chars is not None:
            fields["summary_chars"] = summary_chars
        if error_code is not None:
            fields["error_code"] = error_code
        self._tracer.record("compaction", **fields)

    def _auto_compact(self, user_text: str) -> None:
        estimate = estimate_tokens(self._session.records, user_text)
        if should_auto_compact(estimate, self._model_config.context_window):
            self._compact("auto")

    def _run_stream(
        self,
        stream: Iterator[Any],
        state: _TurnState,
        run_config: RunnableConfig,
    ) -> Iterator[Event]:
        for namespace, mode, chunk in _iter_stream_items(stream):
            if state.pending_remember:
                self._apply_pending_remember(state)
            if mode == "messages":
                event = self._on_messages_chunk(chunk, state, namespace)
                if event is not None:
                    yield event
            elif mode == "updates":
                if not isinstance(chunk, Mapping):
                    continue
                interrupt_chunk = chunk.get("__interrupt__")
                if interrupt_chunk is not None:
                    decisions = yield from self._handle_interrupt(interrupt_chunk, state)
                    resume_command = cast(Any, Command(resume={"decisions": decisions}))
                    resume_stream = self._agent.stream(
                        resume_command,
                        stream_mode=["messages", "updates"],
                        config=run_config,
                        subgraphs=True,
                    )
                    yield from self._run_stream(resume_stream, state, run_config)
                    return
                yield from self._on_updates(chunk, state, namespace)
                if (
                    not namespace
                    and state.stop_requested
                    and "HumanInTheLoopMiddleware.after_model" in chunk
                ):
                    yield from self._finish_stop(state)
                    return

    def _handle_interrupt(
        self,
        interrupt_chunk: Any,
        state: _TurnState,
    ) -> Generator[Event, None, list[dict[str, Any]]]:
        decisions: list[dict[str, Any]] = []
        for name, args in _extract_action_requests(interrupt_chunk):
            pending = _take_pending_call(state, name, args)
            call_id = pending.call_id if pending is not None else self._next_call_id(state)
            agent = None if pending is None else pending.agent
            parent_call_id = None if pending is None else pending.parent_call_id
            risk = self._registry.risk(name)
            if state.stop_requested:
                decisions.append({"type": "reject", "message": rejection_message(name)})
                if agent is None:
                    self._session.append_approval(
                        call_id=call_id, decision=ApprovalChoice.DENY.value
                    )
                state.decisions[call_id] = ApprovalChoice.DENY.value
                self._tracer.record(
                    "approval",
                    **_approval_trace_fields(
                        name=name,
                        call_id=call_id,
                        risk=risk,
                        decision=ApprovalChoice.DENY.value,
                        ok=False,
                        duration_ms=0,
                        agent=agent,
                        parent_call_id=parent_call_id,
                    ),
                )
                continue
            dangerous_reason = self._policy_engine.dangerous_reason(risk, name, args)
            can_remember = self._policy_engine.can_remember(risk, name, args)
            scope = self._policy_engine.remember_scope(risk, name, args)
            threat = self._policy_engine.path_threat(name, args)
            summary = describe_tool_call(name, args, boundary=self._boundary)
            request = ApprovalRequest(
                call_id=call_id,
                tool=name,
                risk=risk,
                args=args,
                summary=summary,
                dangerous=dangerous_reason is not None,
                can_remember=can_remember,
                agent=agent,
                remember_scope=None if scope is None else scope.description,
                outside_targets=tuple(str(path) for path in threat.outside),
                undetermined=threat.undetermined,
            )
            yield self._events.approval_required(
                call_id=call_id,
                tool=name,
                args=args,
                risk=risk.value,
                message=summary,
                agent=agent,
                parent_call_id=parent_call_id,
            )
            started = time.monotonic()
            try:
                choice = self._approve(request)
            except ApprovalError as exc:
                self._tracer.record(
                    "approval",
                    **_approval_trace_fields(
                        name=name,
                        call_id=call_id,
                        risk=risk,
                        decision="error",
                        ok=False,
                        error_code=exc.code,
                        duration_ms=_elapsed_ms(started),
                        agent=agent,
                        parent_call_id=parent_call_id,
                    ),
                )
                yield from self._cancel_pending_calls(state, exc.message)
                raise
            duration_ms = _elapsed_ms(started)
            if choice is ApprovalChoice.REMEMBER and not can_remember:
                choice = ApprovalChoice.ALLOW
            if agent is None:
                self._session.append_approval(call_id=call_id, decision=choice.value)
            state.decisions[call_id] = choice.value
            self._tracer.record(
                "approval",
                **_approval_trace_fields(
                    name=name,
                    call_id=call_id,
                    risk=risk,
                    decision=choice.value,
                    ok=choice is not ApprovalChoice.DENY,
                    duration_ms=duration_ms,
                    agent=agent,
                    parent_call_id=parent_call_id,
                ),
            )
            if choice is ApprovalChoice.DENY:
                decisions.append({"type": "reject", "message": rejection_message(name)})
                state.consecutive_rejections += 1
                if state.consecutive_rejections >= MAX_CONSECUTIVE_REJECTIONS:
                    state.stop_requested = True
            else:
                decisions.append({"type": "approve"})
                state.consecutive_rejections = 0
                if choice is ApprovalChoice.REMEMBER:
                    state.pending_remember.append((risk, name, dict(args)))
        return decisions

    def _apply_pending_remember(self, state: _TurnState) -> None:
        for risk, tool, args in state.pending_remember:
            self._policy_engine.remember(risk, tool, args)
        state.pending_remember.clear()

    def _finish_stop(self, state: _TurnState) -> Iterator[Event]:
        yield from self._cancel_pending_calls(state, "本轮已自动停止，该工具调用未执行。")
        state.messages.append(AIMessage(content=REJECTION_STOP_MESSAGE))
        yield self._events.text_delta(REJECTION_STOP_MESSAGE)

    def _cancel_pending_calls(self, state: _TurnState, message: str) -> Iterator[Event]:
        while state.pending_calls:
            pending = state.pending_calls[0]
            state.decisions.setdefault(pending.call_id, "deny")
            tool_message = ToolMessage(
                content=message,
                name=pending.tool,
                tool_call_id=pending.call_id,
                status="error",
            )
            nested = pending.agent is not None
            if not nested:
                state.messages.append(tool_message)
            yield self._finish_tool_call(
                tool_message,
                state,
                args=pending.args,
                nested=nested,
            )

    def _next_call_id(self, state: _TurnState) -> str:
        state.call_counter += 1
        return f"call-{state.call_counter}"

    def _recall_block(self, user_text: str) -> tuple[str, Event | None]:
        if self._memory is None or not self._config.memory.auto_recall:
            return "", None
        started = time.monotonic()
        recall = self._memory.recall(user_text)
        duration_ms = _elapsed_ms(started)
        if recall is None or not recall.available:
            self._tracer.record(
                "memory",
                name="recall",
                bank=self._memory.bank_id,
                ok=False,
                duration_ms=duration_ms,
                reason="provider_unavailable" if recall is None else recall.reason,
            )
            return "", self._events.memory_warning(
                MEMORY_RECALL_DEGRADED,
                MEMORY_UNAVAILABLE_MESSAGE,
            )
        self._session.append_memory_recall(
            bank=recall.bank,
            query=user_text,
            hits=recall.hits,
            injected_chars=recall.injected_chars,
            provenance_available=recall.provenance_available,
            provenance_missing=recall.provenance_missing,
        )
        self._tracer.record(
            "memory",
            name="recall",
            bank=recall.bank,
            hits=recall.hits,
            injected_chars=recall.injected_chars,
            ok=True,
            duration_ms=duration_ms,
            provenance_available=recall.provenance_available,
            provenance_missing=recall.provenance_missing,
        )
        return recall.block, None

    def _messages_for_model(self, user_text: str, memory_block: str) -> list[AnyMessage]:
        messages = list(self._history)
        if memory_block:
            messages[-1] = HumanMessage(content=compose_user_content(user_text, memory_block))
        return messages

    def _retain_turn(self, user_text: str, assistant_text: str) -> Event | None:
        if self._memory is None or not self._config.memory.auto_retain:
            return None
        started = time.monotonic()
        outcome = self._memory.retain_turn(user_text, assistant_text)
        duration_ms = _elapsed_ms(started)
        if outcome.state == "unavailable":
            self._session.append_memory_retain(
                bank=outcome.bank,
                chars=outcome.chars,
                operation_id=None,
                candidate_count=outcome.candidate_count,
                retained_count=outcome.retained_count,
                discarded_count=outcome.discarded_count,
                outcome="unavailable",
            )
            self._tracer.record(
                "memory",
                name="retain",
                bank=self._memory.bank_id,
                ok=False,
                duration_ms=duration_ms,
                outcome="unavailable",
                candidate_count=outcome.candidate_count,
                retained_count=outcome.retained_count,
                discarded_count=outcome.discarded_count,
            )
            return self._events.memory_warning(
                MEMORY_RETAIN_DEGRADED,
                MEMORY_UNAVAILABLE_MESSAGE,
            )
        if outcome.state == "rejected":
            self._session.append_memory_retain(
                bank=outcome.bank,
                chars=0,
                operation_id=None,
                candidate_count=outcome.candidate_count,
                retained_count=0,
                discarded_count=outcome.discarded_count,
                outcome="rejected",
                reason=outcome.reason,
            )
            self._tracer.record(
                "memory",
                name="retain",
                bank=self._memory.bank_id,
                ok=True,
                duration_ms=duration_ms,
                outcome="rejected",
                reason=outcome.reason,
                candidate_count=outcome.candidate_count,
                retained_count=outcome.retained_count,
                discarded_count=outcome.discarded_count,
            )
            return None
        self._session.append_memory_retain(
            bank=outcome.bank,
            chars=outcome.chars,
            operation_id=outcome.operation_id,
            candidate_count=outcome.candidate_count,
            retained_count=outcome.retained_count,
            discarded_count=outcome.discarded_count,
            outcome="accepted",
        )
        fields: dict[str, Any] = {
            "name": "retain",
            "bank": outcome.bank,
            "chars": outcome.chars,
            "ok": True,
            "duration_ms": duration_ms,
            "outcome": "accepted",
            "candidate_count": outcome.candidate_count,
            "retained_count": outcome.retained_count,
            "discarded_count": outcome.discarded_count,
        }
        if outcome.operation_id is not None:
            fields["operation_id"] = outcome.operation_id
        self._tracer.record("memory", **fields)
        return None

    def _is_unavailable_reflect(self, tool: str | None, content: str | None) -> bool:
        return reflect_payload_is_failed(tool or "", content)

    def _create_model(self, model_config: ModelConfig, model_name: str) -> BaseChatModel:
        if self._model_builder is not None:
            return self._model_builder(model_config, model_name)
        return self._model_factory(model_name)

    def _build_agent(self, model: BaseChatModel | None = None) -> AgentGraph:
        resolved_model = (
            self._create_model(self._model_config, self._model_name) if model is None else model
        )
        self._model = resolved_model
        raw_ask_user = [create_ask_user_tool(self._ask)]
        self._registry.validate_group_tools("ask_user", [tool.name for tool in raw_ask_user])
        ask_user_tool = next(
            (tool for tool in raw_ask_user if self._registry.is_enabled(tool.name)),
            None,
        )
        memory_tools: list[BaseTool] = []
        if self._memory is not None:
            raw_memory_tools = create_memory_tools(self._memory)
            self._registry.validate_group_tools("memory", [tool.name for tool in raw_memory_tools])
            memory_tools = [
                tool for tool in raw_memory_tools if self._registry.is_enabled(tool.name)
            ]
        boundary = self._boundary
        raw_shell_tools = [
            create_run_shell_tool(
                ShellSettings(
                    boundary=boundary,
                    session_id=self._session.meta.id,
                    timeout_s=self._config.tools.shell_timeout_s,
                    max_output_chars=self._config.tools.shell_max_output_chars,
                    env_passthrough=tuple(self._config.tools.shell_env_passthrough),
                )
            )
        ]
        self._registry.validate_group_tools("shell", [tool.name for tool in raw_shell_tools])
        shell_tool = next(
            (tool for tool in raw_shell_tools if self._registry.is_enabled(tool.name)),
            None,
        )
        raw_office_tools = office_tools_module.create_office_tools(
            office_tools_module.OfficeSettings(
                boundary=boundary,
                session_id=self._session.meta.id,
                view_max_rows=self._config.tools.office_view_max_rows,
                env_passthrough=tuple(self._config.tools.shell_env_passthrough),
            )
        )
        self._registry.validate_group_tools("office", [tool.name for tool in raw_office_tools])
        office_tools = [tool for tool in raw_office_tools if self._registry.is_enabled(tool.name)]
        raw_image_tools = create_image_tools(ImageSettings(boundary=boundary))
        self._registry.validate_group_tools("image", [tool.name for tool in raw_image_tools])
        image_tools = [tool for tool in raw_image_tools if self._registry.is_enabled(tool.name)]
        self._registry.validate_group_tools("mcp", [spec.meta.name for spec in self._mcp_tools])
        mcp_tools = [
            spec.tool for spec in self._mcp_tools if self._registry.is_enabled(spec.meta.name)
        ]
        raw_web_tools = create_web_tools(
            web_settings_from_config(self._config, self._session.meta.id)
        )
        self._registry.validate_group_tools("web", [tool.name for tool in raw_web_tools])
        web_tools = [tool for tool in raw_web_tools if self._registry.is_enabled(tool.name)]
        self._checkpointer = InMemorySaver()
        return build_agent(
            self._config,
            resolved_model,
            self.workspace,
            ask_user_tool,
            memory_tools,
            shell_tool,
            office_tools,
            boundary=boundary,
            registry=self._registry,
            policy_engine=self._policy_engine,
            checkpointer=self._checkpointer,
            image_tools=image_tools,
            system_prompt=build_system_prompt(
                SYSTEM_PROMPT,
                self._context,
                skill_prompt=load_skill_prompt(self._active_skill),
            ),
            mcp_tools=mcp_tools,
            web_tools=web_tools,
            skills_sources=self._skill_sources(),
            skills_cache=self._skills_cache,
        )

    def _skill_sources(self) -> tuple[str, ...]:
        source = self._custom_skills.source
        return () if source is None else (source.as_posix(),)

    def _on_messages_chunk(
        self,
        chunk: Any,
        state: _TurnState,
        namespace: tuple[str, ...],
    ) -> Event | None:
        message, metadata = chunk
        if namespace:
            self._track_subagent(namespace, metadata, state)
            return None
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

    def _track_subagent(
        self,
        namespace: tuple[str, ...],
        metadata: Any,
        state: _TurnState,
    ) -> None:
        if not isinstance(metadata, Mapping):
            return
        existing = state.subagents.get(namespace)
        raw_name = metadata.get("lc_agent_name")
        name = (
            raw_name
            if isinstance(raw_name, str) and raw_name and raw_name != "None"
            else (existing.name if existing is not None else "subagent")
        )
        raw_parent = metadata.get("lc_subagent_tool_call_id")
        parent_call_id = (
            raw_parent
            if isinstance(raw_parent, str) and raw_parent
            else (existing.parent_call_id if existing is not None else None)
        )
        if (
            existing is not None
            and existing.name == name
            and existing.parent_call_id == parent_call_id
        ):
            return
        state.subagents[namespace] = _SubagentRef(name=name, parent_call_id=parent_call_id)

    def _resolve_subagent_ref(
        self,
        namespace: tuple[str, ...],
        message: AIMessage,
        state: _TurnState,
    ) -> _SubagentRef:
        ref = state.subagents.get(namespace)
        name = ref.name if ref is not None else "subagent"
        parent_call_id = ref.parent_call_id if ref is not None else None
        if name == "subagent" and isinstance(message.name, str) and message.name:
            name = message.name
        if parent_call_id is None:
            parent_call_id = _active_task_call_id(state)
        resolved = _SubagentRef(name=name, parent_call_id=parent_call_id)
        state.subagents[namespace] = resolved
        return resolved

    def _on_updates(
        self,
        chunk: Any,
        state: _TurnState,
        namespace: tuple[str, ...],
    ) -> Iterator[Event]:
        if not isinstance(chunk, Mapping):
            return
        model_update = chunk.get("model")
        if isinstance(model_update, Mapping):
            for message in _messages_from_update(model_update):
                if not isinstance(message, AIMessage):
                    continue
                _collect_usage(message, state)
                if namespace:
                    ref = self._resolve_subagent_ref(namespace, message, state)
                    for call in message.tool_calls:
                        yield self._start_tool_call(call, state, subagent=ref)
                    continue
                state.messages.append(message)
                text = _extract_text(message.content)
                if text and state.deltas_since_model_update == 0:
                    state.text += text
                    yield self._events.text_delta(text)
                state.deltas_since_model_update = 0
                for call in message.tool_calls:
                    yield self._start_tool_call(call, state)
        hitl_update = chunk.get("HumanInTheLoopMiddleware.after_model")
        if isinstance(hitl_update, Mapping):
            yield from self._finish_tool_messages(hitl_update, state, nested=bool(namespace))
        tools_update = chunk.get("tools")
        if isinstance(tools_update, Mapping):
            yield from self._finish_tool_messages(tools_update, state, nested=bool(namespace))

    def _finish_tool_messages(
        self,
        update: Mapping[str, Any],
        state: _TurnState,
        *,
        nested: bool,
    ) -> Iterator[Event]:
        for message in _messages_from_update(update):
            if not isinstance(message, ToolMessage):
                continue
            if not nested:
                state.messages.append(message)
            tool_end = self._finish_tool_call(message, state, nested=nested)
            yield tool_end
            if self._is_unavailable_reflect(tool_end.tool, tool_end.text):
                yield self._events.memory_warning(
                    MEMORY_REFLECT_DEGRADED,
                    MEMORY_UNAVAILABLE_MESSAGE,
                )

    def _start_tool_call(
        self,
        call: ToolCall,
        state: _TurnState,
        subagent: _SubagentRef | None = None,
    ) -> Event:
        raw_id = call.get("id")
        call_id = raw_id if isinstance(raw_id, str) and raw_id else self._next_call_id(state)
        raw_name = call.get("name")
        tool = raw_name if isinstance(raw_name, str) else ""
        raw_args = call.get("args")
        args: dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}
        risk = self._registry.risk(tool)
        action = self._policy_engine.action_for(risk, tool, args)
        if action is ApprovalAction.ALLOW:
            state.decisions[call_id] = "allow"
        elif action is ApprovalAction.DENY:
            state.decisions[call_id] = "deny"
        agent = None if subagent is None else subagent.name
        parent_call_id = None if subagent is None else subagent.parent_call_id
        state.tool_started[call_id] = time.monotonic()
        state.pending_calls.append(
            _PendingCall(
                call_id=call_id,
                tool=tool,
                args=args,
                agent=agent,
                parent_call_id=parent_call_id,
            )
        )
        if agent is None:
            self._session.append_tool_call(
                call_id=call_id,
                name=tool,
                args=args,
                risk=risk.value,
            )
        return self._events.tool_call_start(
            call_id=call_id,
            tool=tool,
            args=args,
            risk=risk.value,
            agent=agent,
            parent_call_id=parent_call_id,
        )

    def _finish_tool_call(
        self,
        message: ToolMessage,
        state: _TurnState,
        *,
        args: dict[str, Any] | None = None,
        nested: bool = False,
    ) -> Event:
        call_id = message.tool_call_id
        started = state.tool_started.pop(call_id, None)
        duration_ms = int((time.monotonic() - started) * 1000) if started is not None else 0
        pending = next(
            (pending for pending in state.pending_calls if pending.call_id == call_id),
            None,
        )
        resolved_args = args if args is not None else (None if pending is None else pending.args)
        agent = None if pending is None else pending.agent
        parent_call_id = None if pending is None else pending.parent_call_id
        state.pending_calls = [
            pending for pending in state.pending_calls if pending.call_id != call_id
        ]
        tool = message.name or ""
        content = _extract_text(message.content)
        ok = message.status != "error" and not reflect_payload_is_failed(
            message.name or "", content
        )
        risk = self._registry.risk(tool)
        meta = self._registry.meta(tool)
        decision = state.decisions.pop(call_id, "allow" if ok else "deny")
        args_payload = resolved_args if resolved_args is not None else {}
        args_chars = len(json.dumps(args_payload, ensure_ascii=False, sort_keys=True, default=str))
        trace_fields: dict[str, Any] = {
            "name": tool,
            "group": "" if meta is None else meta.group,
            "risk": risk.value,
            "decision": decision,
            "ok": ok,
            "duration_ms": duration_ms,
            "args": args_payload,
            "output": content,
            "args_chars": args_chars,
            "output_chars": len(content),
        }
        if agent is not None:
            trace_fields["agent"] = agent
        if parent_call_id is not None:
            trace_fields["parent_call_id"] = parent_call_id
        self._tracer.record("tool_call", **trace_fields)
        if not nested:
            self._session.append_tool_result(call_id=call_id, name=tool, ok=ok, content=content)
        return self._events.tool_call_end(
            call_id=call_id,
            tool=tool,
            ok=ok,
            text=content,
            duration_ms=duration_ms,
            agent=agent,
            parent_call_id=parent_call_id,
        )


def _iter_stream_items(
    stream: Iterator[Any],
) -> Iterator[tuple[tuple[str, ...], str, Any]]:
    for item in stream:
        if len(item) == 3:
            namespace, mode, chunk = item
            yield tuple(namespace), mode, chunk
        else:
            mode, chunk = item
            yield (), mode, chunk


def _active_task_call_id(state: _TurnState) -> str | None:
    for pending in reversed(state.pending_calls):
        if pending.tool == "task" and pending.agent is None:
            return pending.call_id
    return None


def _approval_trace_fields(
    *,
    name: str,
    call_id: str,
    risk: RiskLevel,
    decision: str,
    ok: bool,
    duration_ms: int,
    agent: str | None,
    parent_call_id: str | None,
    error_code: str | None = None,
) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "name": name,
        "call_id": call_id,
        "risk": risk.value,
        "decision": decision,
        "ok": ok,
        "duration_ms": duration_ms,
    }
    if error_code is not None:
        fields["error_code"] = error_code
    if agent is not None:
        fields["agent"] = agent
    if parent_call_id is not None:
        fields["parent_call_id"] = parent_call_id
    return fields


def _extract_action_requests(interrupt_chunk: Any) -> list[tuple[str, dict[str, Any]]]:
    interrupts = interrupt_chunk if isinstance(interrupt_chunk, list | tuple) else [interrupt_chunk]
    requests: list[tuple[str, dict[str, Any]]] = []
    for item in interrupts:
        value = getattr(item, "value", None)
        if not isinstance(value, Mapping):
            continue
        raw_actions = value.get("action_requests")
        if not isinstance(raw_actions, list):
            continue
        for action in raw_actions:
            if not isinstance(action, Mapping):
                continue
            name = action.get("name")
            raw_args = action.get("args")
            if isinstance(name, str):
                args: dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}
                requests.append((name, args))
    return requests


def _take_pending_call(
    state: _TurnState,
    name: str,
    args: dict[str, Any],
) -> _PendingCall | None:
    for pending in state.pending_calls:
        if not pending.claimed and pending.tool == name and pending.args == args:
            pending.claimed = True
            return pending
    return None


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


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _stderr_warn(message: str) -> None:
    sys.stderr.write(f"警告：{message}\n")
    sys.stderr.flush()
