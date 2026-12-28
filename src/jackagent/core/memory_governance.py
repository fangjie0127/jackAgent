from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from jackagent.core.memory import MemoryEntry

MemoryGovernanceState = Literal["available", "not_found", "unsupported", "unavailable"]
MemoryListState = Literal["available", "unsupported", "unavailable"]


class MemoryGovernanceValidationError(ValueError):
    pass


@dataclass(frozen=True)
class MemoryListResult:
    bank: str
    entries: tuple[MemoryEntry, ...]
    total: int
    limit: int
    offset: int
    state: MemoryListState
    reason: str | None = None


def has_status(exc: BaseException, *statuses: int) -> bool:
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if getattr(current, "status", None) in statuses:
            return True
        current = current.__cause__ or current.__context__
    return False


def is_not_implemented(exc: BaseException) -> bool:
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, NotImplementedError):
            return True
        if "NotImplemented" in type(current).__name__:
            return True
        if "not implemented" in str(current).lower():
            return True
        current = current.__cause__ or current.__context__
    return False


def classify_provider_failure(exc: BaseException) -> tuple[MemoryGovernanceState, str]:
    if is_not_implemented(exc) or has_status(exc, 405, 501):
        return "unsupported", "provider_capability_unsupported"
    return "unavailable", "provider_unavailable"
