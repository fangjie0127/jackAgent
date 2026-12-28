from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from jackagent.core.memory import MemoryEntry

MEMORY_INVALIDATION_REASON = "jackagent-user-delete"

MemoryGovernanceState = Literal[
    "available",
    "not_found",
    "unsupported",
    "unavailable",
    "failed",
]
GovernanceFailureState = Literal["unsupported", "unavailable"]
TargetFailureState = Literal["not_found", "unsupported", "unavailable"]
MemoryListState = Literal["available", "unsupported", "unavailable"]
MemoryDeleteState = Literal[
    "invalidated",
    "already_invalidated",
    "not_found",
    "not_curatable",
    "unsupported",
    "unavailable",
    "failed",
]
MemoryPurgeState = Literal["purged", "unsupported", "unavailable"]


class MemoryGovernanceValidationError(ValueError):
    pass


class MemoryProviderResponseError(RuntimeError):
    pass


@dataclass(frozen=True)
class MemoryInvalidationRequest:
    state: Literal["invalidated"] = "invalidated"
    reason: str = MEMORY_INVALIDATION_REASON


@dataclass(frozen=True)
class MemoryListResult:
    bank: str
    entries: tuple[MemoryEntry, ...]
    total: int
    limit: int
    offset: int
    state: MemoryListState
    reason: str | None = None


@dataclass(frozen=True)
class MemoryDeleteResult:
    bank: str
    memory_id: str
    document_id: str | None
    result: MemoryDeleteState
    memory_units_deleted: int = 0
    reason: str | None = None


@dataclass(frozen=True)
class MemoryPurgeResult:
    bank: str
    result: MemoryPurgeState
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


def classify_provider_failure(exc: BaseException) -> tuple[GovernanceFailureState, str]:
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, MemoryProviderResponseError):
            return "unavailable", "provider_response_malformed"
        current = current.__cause__ or current.__context__
    if is_not_implemented(exc) or has_status(exc, 405, 501):
        return "unsupported", "provider_capability_unsupported"
    return "unavailable", "provider_unavailable"


def classify_target_failure(exc: BaseException) -> tuple[TargetFailureState, str]:
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if getattr(current, "status", None) == 404 or "NotFound" in type(current).__name__:
            return "not_found", "target_not_found"
        current = current.__cause__ or current.__context__
    return classify_provider_failure(exc)
