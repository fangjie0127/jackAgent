from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any, Literal

EventType = Literal[
    "text_delta",
    "tool_call_start",
    "tool_call_end",
    "approval_required",
    "turn_end",
    "error",
    "memory_warning",
]


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True, slots=True)
class Event:
    type: EventType
    seq: int
    ts: str
    session_id: str
    text: str | None = None
    call_id: str | None = None
    tool: str | None = None
    args: dict[str, Any] | None = None
    risk: str | None = None
    ok: bool | None = None
    duration_ms: int | None = None
    code: str | None = None
    message: str | None = None
    usage: dict[str, int] | None = None
    agent: str | None = None
    parent_call_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {key: value for key, value in asdict(self).items() if value is not None}


class EventFactory:
    def __init__(self, session_id: str, clock: Callable[[], str] = utc_now_iso) -> None:
        self._session_id = session_id
        self._clock = clock
        self._seq = 0

    @property
    def session_id(self) -> str:
        return self._session_id

    def text_delta(self, text: str) -> Event:
        return self._next("text_delta", text=text)

    def tool_call_start(
        self,
        *,
        call_id: str,
        tool: str,
        args: dict[str, Any],
        risk: str,
        agent: str | None = None,
        parent_call_id: str | None = None,
    ) -> Event:
        return self._next(
            "tool_call_start",
            call_id=call_id,
            tool=tool,
            args=args,
            risk=risk,
            agent=agent,
            parent_call_id=parent_call_id,
        )

    def tool_call_end(
        self,
        *,
        call_id: str,
        tool: str,
        ok: bool,
        text: str,
        duration_ms: int,
        agent: str | None = None,
        parent_call_id: str | None = None,
    ) -> Event:
        return self._next(
            "tool_call_end",
            call_id=call_id,
            tool=tool,
            ok=ok,
            text=text,
            duration_ms=duration_ms,
            agent=agent,
            parent_call_id=parent_call_id,
        )

    def approval_required(
        self,
        *,
        call_id: str,
        tool: str,
        args: dict[str, Any],
        risk: str,
        message: str,
        agent: str | None = None,
        parent_call_id: str | None = None,
    ) -> Event:
        return self._next(
            "approval_required",
            call_id=call_id,
            tool=tool,
            args=args,
            risk=risk,
            message=message,
            agent=agent,
            parent_call_id=parent_call_id,
        )

    def turn_end(self, usage: dict[str, int] | None) -> Event:
        return self._next("turn_end", usage=usage)

    def error(self, code: str, message: str) -> Event:
        return self._next("error", code=code, message=message)

    def memory_warning(self, code: str, message: str) -> Event:
        return self._next("memory_warning", code=code, message=message)

    def _next(self, type_: EventType, **fields: Any) -> Event:
        self._seq += 1
        return Event(
            type=type_,
            seq=self._seq,
            ts=self._clock(),
            session_id=self._session_id,
            **fields,
        )
