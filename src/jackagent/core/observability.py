from __future__ import annotations

import contextlib
import json
import os
import secrets
import sys
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, fields, is_dataclass
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage
from langchain_core.outputs import LLMResult

from jackagent.config import ObservabilityConfig
from jackagent.core.events import utc_now_iso
from jackagent.security.redact import REDACTED, is_secret_key, redact_mapping, redact_string

LANGFUSE_PUBLIC_KEY_ENV = "LANGFUSE_PUBLIC_KEY"
LANGFUSE_SECRET_KEY_ENV = "LANGFUSE_SECRET_KEY"
LANGFUSE_BASE_URL_ENV = "LANGFUSE_BASE_URL"
LANGFUSE_MISSING_EXTRA_HINT = "未安装 langfuse 可选依赖，请执行 uv sync --extra langfuse"

SpanName = Literal[
    "session",
    "turn",
    "model_call",
    "tool_call",
    "memory",
    "compaction",
    "approval",
]


def default_trace_dir() -> Path:
    return Path.home() / ".jackagent" / "traces"


def resolve_trace_dir(config: ObservabilityConfig) -> Path:
    return Path(config.trace_dir).expanduser()


def trace_file_path(trace_dir: Path, session_id: str) -> Path:
    return trace_dir / f"{session_id}.jsonl"


def _stderr_warn(message: str) -> None:
    sys.stderr.write(f"警告：{message}\n")
    sys.stderr.flush()


class TraceRecorder:
    def __init__(
        self,
        config: ObservabilityConfig,
        *,
        enabled: bool = True,
        warn: Callable[[str], None] | None = None,
        clock: Callable[[], str] = utc_now_iso,
        trace_dir: Path | None = None,
    ) -> None:
        self._config = config
        self._enabled = enabled and config.provider != "none"
        self._warn = _stderr_warn if warn is None else warn
        self._clock = clock
        self._trace_dir = resolve_trace_dir(config) if trace_dir is None else trace_dir
        self._session_id: str | None = None
        self._trace_id: str | None = None
        self._turn = 0
        self._failed = False

    @property
    def enabled(self) -> bool:
        return self._enabled and self._session_id is not None and not self._failed

    @property
    def session_id(self) -> str | None:
        return self._session_id

    @property
    def trace_id(self) -> str | None:
        return self._trace_id

    @property
    def current_turn(self) -> int:
        return self._turn

    def bind_session(self, session_id: str) -> None:
        self._session_id = session_id
        self._trace_id = secrets.token_hex(8)
        self._turn = 0

    def start_turn(self) -> int:
        self._turn += 1
        return self._turn

    def record(self, span: SpanName, **fields: Any) -> None:
        session_id = self._session_id
        if not self.enabled or session_id is None:
            return
        payload: dict[str, Any] = {
            "trace_id": self._trace_id,
            "session_id": session_id,
            "span": span,
            "ts": self._clock(),
        }
        if span != "session" and self._turn > 0:
            payload["turn"] = self._turn
        payload.update(fields)
        if not self._config.capture_tool_io:
            payload.pop("args", None)
            payload.pop("output", None)
        if self._config.redact:
            payload = redact_mapping(payload)
        path = trace_file_path(self._trace_dir, session_id)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
        except (OSError, TypeError, ValueError) as exc:
            self._failed = True
            self._warn(f"trace 写入失败：{exc}。已停止记录 trace，不影响对话。")


class TraceCallbackHandler(BaseCallbackHandler):
    run_inline = True

    def __init__(self, tracer: TraceRecorder, model_name: Callable[[], str]) -> None:
        self._tracer = tracer
        self._model_name = model_name
        self._started: dict[UUID, float] = {}

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        self._started[run_id] = time.monotonic()

    def on_llm_end(
        self,
        response: LLMResult,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        **kwargs: Any,
    ) -> None:
        duration_ms = self._elapsed_ms(run_id)
        fields: dict[str, Any] = {
            "model": self._model_name(),
            "duration_ms": duration_ms,
            "ok": True,
        }
        usage = _extract_usage(response)
        if usage is not None:
            input_tokens, output_tokens, total_tokens = usage
            fields["input_tokens"] = input_tokens
            fields["output_tokens"] = output_tokens
            fields["total_tokens"] = total_tokens
        self._tracer.record("model_call", **fields)

    def on_llm_error(
        self,
        error: BaseException,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        **kwargs: Any,
    ) -> None:
        self._tracer.record(
            "model_call",
            model=self._model_name(),
            duration_ms=self._elapsed_ms(run_id),
            ok=False,
            error=str(error),
        )

    def _elapsed_ms(self, run_id: UUID) -> int:
        started = self._started.pop(run_id, None)
        if started is None:
            return 0
        return int((time.monotonic() - started) * 1000)


@dataclass(frozen=True)
class LangfuseSettings:
    public_key: str
    secret_key: str
    base_url: str


@dataclass(frozen=True)
class LangfuseConnectionStatus:
    ok: bool
    detail: str


def _redact_langfuse_data(*, data: Any, **kwargs: Any) -> Any:
    return _redact_langfuse_value(data)


def _redact_langfuse_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact_string(value)
    if isinstance(value, Mapping):
        return {
            key: REDACTED
            if isinstance(key, str) and is_secret_key(key)
            else _redact_langfuse_value(item)
            for key, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [_redact_langfuse_value(item) for item in value]
    if is_dataclass(value) and not isinstance(value, type):
        return {
            field.name: _redact_langfuse_value(getattr(value, field.name))
            for field in fields(value)
        }
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        return _redact_langfuse_value(model_dump())
    return value


def _create_langfuse_client(
    *,
    public_key: str,
    secret_key: str,
    base_url: str,
    mask: Callable[..., Any] | None,
) -> Any:
    from langfuse import Langfuse

    if mask is None:
        return Langfuse(public_key=public_key, secret_key=secret_key, base_url=base_url)
    return Langfuse(public_key=public_key, secret_key=secret_key, base_url=base_url, mask=mask)


def _create_langfuse_handler(*, public_key: str) -> BaseCallbackHandler:
    from langfuse.langchain import CallbackHandler

    return CallbackHandler(public_key=public_key)


def _read_langfuse_settings() -> tuple[LangfuseSettings | None, tuple[str, ...]]:
    values: dict[str, str] = {}
    missing: list[str] = []
    for name in (LANGFUSE_PUBLIC_KEY_ENV, LANGFUSE_SECRET_KEY_ENV, LANGFUSE_BASE_URL_ENV):
        value = os.environ.get(name, "").strip()
        if not value:
            missing.append(name)
        values[name] = value
    if missing:
        return None, tuple(missing)
    return (
        LangfuseSettings(
            public_key=values[LANGFUSE_PUBLIC_KEY_ENV],
            secret_key=values[LANGFUSE_SECRET_KEY_ENV],
            base_url=values[LANGFUSE_BASE_URL_ENV],
        ),
        (),
    )


def _langfuse_degraded(reason: str) -> str:
    return f"Langfuse 上报不可用：{reason}。已降级到本地 trace，不影响对话。"


def _error_text(exc: BaseException) -> str:
    text = " ".join(str(exc).split())
    return text or type(exc).__name__


def _shutdown_client(client: Any) -> None:
    with contextlib.suppress(Exception):
        client.shutdown()


def _missing_env_reason(missing: tuple[str, ...]) -> str:
    return f"缺少环境变量 {'、'.join(missing)}"


class LangfuseReporter:
    def __init__(
        self,
        config: ObservabilityConfig,
        *,
        enabled: bool = True,
        warn: Callable[[str], None] | None = None,
    ) -> None:
        self._config = config
        self._warn = _stderr_warn if warn is None else warn
        self._client: Any | None = None
        self._handler: BaseCallbackHandler | None = None
        if enabled and config.provider == "langfuse":
            self._init_client()

    @property
    def handler(self) -> BaseCallbackHandler | None:
        return self._handler

    @property
    def enabled(self) -> bool:
        return self._handler is not None

    def close(self) -> None:
        client = self._client
        self._client = None
        self._handler = None
        if client is None:
            return
        try:
            client.shutdown()
        except Exception as exc:
            self._warn(f"关闭 Langfuse 客户端失败：{_error_text(exc)}。")

    def _init_client(self) -> None:
        settings, missing = _read_langfuse_settings()
        if settings is None:
            self._warn(_langfuse_degraded(_missing_env_reason(missing)))
            return
        try:
            client = _create_langfuse_client(
                public_key=settings.public_key,
                secret_key=settings.secret_key,
                base_url=settings.base_url,
                mask=_redact_langfuse_data if self._config.redact else None,
            )
        except ImportError:
            self._warn(_langfuse_degraded(LANGFUSE_MISSING_EXTRA_HINT))
            return
        except Exception as exc:
            self._warn(_langfuse_degraded(f"初始化客户端失败：{_error_text(exc)}"))
            return
        try:
            authenticated = client.auth_check()
        except Exception as exc:
            _shutdown_client(client)
            self._warn(
                _langfuse_degraded(f"无法连接 Langfuse（{settings.base_url}）：{_error_text(exc)}")
            )
            return
        if not authenticated:
            _shutdown_client(client)
            self._warn(
                _langfuse_degraded(
                    f"鉴权失败（{settings.base_url}），"
                    f"请检查 {LANGFUSE_PUBLIC_KEY_ENV} 与 {LANGFUSE_SECRET_KEY_ENV}"
                )
            )
            return
        try:
            handler = _create_langfuse_handler(public_key=settings.public_key)
        except ImportError:
            _shutdown_client(client)
            self._warn(_langfuse_degraded(LANGFUSE_MISSING_EXTRA_HINT))
            return
        except Exception as exc:
            _shutdown_client(client)
            self._warn(_langfuse_degraded(f"初始化回调失败：{_error_text(exc)}"))
            return
        self._client = client
        self._handler = handler


def probe_langfuse_connection() -> LangfuseConnectionStatus:
    settings, missing = _read_langfuse_settings()
    if settings is None:
        return LangfuseConnectionStatus(False, _langfuse_degraded(_missing_env_reason(missing)))
    try:
        client = _create_langfuse_client(
            public_key=settings.public_key,
            secret_key=settings.secret_key,
            base_url=settings.base_url,
            mask=None,
        )
    except ImportError:
        return LangfuseConnectionStatus(False, _langfuse_degraded(LANGFUSE_MISSING_EXTRA_HINT))
    except Exception as exc:
        return LangfuseConnectionStatus(
            False, _langfuse_degraded(f"初始化客户端失败：{_error_text(exc)}")
        )
    try:
        authenticated = client.auth_check()
    except Exception as exc:
        return LangfuseConnectionStatus(
            False,
            _langfuse_degraded(f"无法连接 Langfuse（{settings.base_url}）：{_error_text(exc)}"),
        )
    finally:
        _shutdown_client(client)
    if not authenticated:
        return LangfuseConnectionStatus(
            False,
            _langfuse_degraded(
                f"鉴权失败（{settings.base_url}），"
                f"请检查 {LANGFUSE_PUBLIC_KEY_ENV} 与 {LANGFUSE_SECRET_KEY_ENV}"
            ),
        )
    return LangfuseConnectionStatus(True, f"已连接（{settings.base_url}）")


def _extract_usage(response: LLMResult) -> tuple[int, int, int] | None:
    input_tokens = 0
    output_tokens = 0
    total_tokens = 0
    found = False
    for generation_list in response.generations:
        for generation in generation_list:
            message = getattr(generation, "message", None)
            usage = getattr(message, "usage_metadata", None)
            if not isinstance(usage, Mapping):
                continue
            found = True
            input_tokens += _as_count(usage.get("input_tokens"))
            output_tokens += _as_count(usage.get("output_tokens"))
            total_tokens += _as_count(usage.get("total_tokens"))
    if found:
        if total_tokens == 0:
            total_tokens = input_tokens + output_tokens
        return input_tokens, output_tokens, total_tokens
    llm_output = response.llm_output
    if not isinstance(llm_output, Mapping):
        return None
    token_usage = llm_output.get("token_usage")
    if not isinstance(token_usage, Mapping):
        token_usage = llm_output.get("usage")
    if not isinstance(token_usage, Mapping):
        return None
    input_tokens = _as_count(token_usage.get("prompt_tokens", token_usage.get("input_tokens")))
    output_tokens = _as_count(
        token_usage.get("completion_tokens", token_usage.get("output_tokens"))
    )
    total_tokens = _as_count(token_usage.get("total_tokens"))
    if total_tokens == 0:
        total_tokens = input_tokens + output_tokens
    return input_tokens, output_tokens, total_tokens


def _as_count(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


@dataclass(frozen=True)
class TraceStats:
    sessions: int = 0
    turns: int = 0
    model_calls: int = 0
    tool_calls: int = 0
    approvals: int = 0
    memory_calls: int = 0
    compactions: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    turn_duration_ms: int = 0
    model_duration_ms: int = 0
    tool_duration_ms: int = 0
    approval_duration_ms: int = 0
    memory_duration_ms: int = 0
    compaction_duration_ms: int = 0


_SPAN_COUNT_FIELDS: dict[str, str] = {
    "turn": "turns",
    "model_call": "model_calls",
    "tool_call": "tool_calls",
    "approval": "approvals",
    "memory": "memory_calls",
    "compaction": "compactions",
}

_SPAN_DURATION_FIELDS: dict[str, str] = {
    "turn": "turn_duration_ms",
    "model_call": "model_duration_ms",
    "tool_call": "tool_duration_ms",
    "approval": "approval_duration_ms",
    "memory": "memory_duration_ms",
    "compaction": "compaction_duration_ms",
}


def summarize_trace(records: Iterable[Mapping[str, Any]]) -> TraceStats:
    sessions: set[str] = set()
    counts = {field: 0 for field in _SPAN_COUNT_FIELDS.values()}
    durations = {field: 0 for field in _SPAN_DURATION_FIELDS.values()}
    model_input = 0
    model_output = 0
    turn_input = 0
    turn_output = 0
    for record in records:
        session_id = record.get("session_id")
        if isinstance(session_id, str) and session_id:
            sessions.add(session_id)
        span = record.get("span")
        if not isinstance(span, str):
            continue
        count_field = _SPAN_COUNT_FIELDS.get(span)
        if count_field is not None:
            counts[count_field] += 1
        duration_field = _SPAN_DURATION_FIELDS.get(span)
        if duration_field is not None:
            durations[duration_field] += _as_count(record.get("duration_ms"))
        if span == "model_call":
            model_input += _as_count(record.get("input_tokens"))
            model_output += _as_count(record.get("output_tokens"))
        elif span == "turn":
            turn_input += _as_count(record.get("input_tokens"))
            turn_output += _as_count(record.get("output_tokens"))
    if counts["model_calls"] > 0:
        input_tokens = model_input
        output_tokens = model_output
    else:
        input_tokens = turn_input
        output_tokens = turn_output
    return TraceStats(
        sessions=len(sessions),
        turns=counts["turns"],
        model_calls=counts["model_calls"],
        tool_calls=counts["tool_calls"],
        approvals=counts["approvals"],
        memory_calls=counts["memory_calls"],
        compactions=counts["compactions"],
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        turn_duration_ms=durations["turn_duration_ms"],
        model_duration_ms=durations["model_duration_ms"],
        tool_duration_ms=durations["tool_duration_ms"],
        approval_duration_ms=durations["approval_duration_ms"],
        memory_duration_ms=durations["memory_duration_ms"],
        compaction_duration_ms=durations["compaction_duration_ms"],
    )


def estimate_cost(stats: TraceStats, config: ObservabilityConfig) -> float:
    return (
        stats.input_tokens * config.input_cost_per_1m_tokens
        + stats.output_tokens * config.output_cost_per_1m_tokens
    ) / 1_000_000


def load_trace_records(trace_dir: Path, session_id: str | None = None) -> list[dict[str, Any]]:
    if session_id is not None:
        paths = [trace_file_path(trace_dir, session_id)]
    else:
        if not trace_dir.is_dir():
            return []
        paths = sorted(trace_dir.glob("*.jsonl"))
    records: list[dict[str, Any]] = []
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            try:
                data = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict):
                records.append(data)
    return records
