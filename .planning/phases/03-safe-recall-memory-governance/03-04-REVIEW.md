---
phase: 03-safe-recall-memory-governance
reviewed: 2026-12-28T07:24:48Z
depth: quick
files_reviewed: 7
files_reviewed_list:
  - src/jackagent/core/memory.py
  - src/jackagent/core/memory_governance.py
  - src/jackagent/core/session.py
  - src/jackagent/cli.py
  - tests/unit/fakes.py
  - tests/unit/test_memory_governance.py
  - tests/unit/test_session.py
findings:
  critical: 0
  warning: 2
  info: 1
  total: 3
status: issues_found
---

# Phase 03-04: Code Review Report

**Reviewed:** 2026-12-28T07:24:48Z
**Depth:** quick
**Files Reviewed:** 7
**Status:** issues_found

## Summary

Reviewed the Phase 3 logical-deletion gap closure across provider invalidation, governance listing/search, CLI confirmation/output, and JSONL audit handling. The implementation keeps memory deletion on `update_memory`, preserves exact-target validation and idempotence, excludes physical-deletion vocabulary, gates mutation behind confirmation, and retains the separate purge path. Scoped quick scans were clean, and the 49 scoped governance/session tests plus scoped Ruff checks passed.

Two provider-response and audit-integrity gaps remain: valid-only listing trusts the provider to obey the requested filter and page size, and audit creation accepts non-integer zero values that later fail strict JSONL loading. One small interface inconsistency leaves the typed invalidation reason unused by the real provider adapter. The supplied diff base `facb4d5d82372f47c770e4c5ff962f663b6a970c` did not resolve; review used the actual plan parent `facb4d5e79db85fb1920317b492f8adb957b8724` and the explicit file scope. Plan assumption A-GOV-08 remains an accepted 422-classification risk rather than a new implementation defect.

## Warnings

### WR-01: Valid-only listing trusts provider filtering and page bounds

**File:** `src/jackagent/core/memory.py:448-468`
**Issue:** `MemoryService.list_memories` requests `state="valid"` but never validates that returned items are valid or that the item count respects `limit`/`total`. A malformed or noncompliant provider response can make invalidated memories—or more entries than requested—appear in default list/search output. This weakens the valid-only invariant instead of failing closed as a malformed provider response.
**Fix:**
```python
for item in items:
    item_state = getattr(item, "state", "valid")
    if item_state is None:
        item_state = "valid"
    if item_state != "valid":
        raise MemoryProviderResponseError("list response contains non-valid memory")
if len(items) > limit or len(items) > total:
    raise MemoryProviderResponseError("list response violates pagination bounds")
entries = tuple(memory_entry_from_item(item) for item in items)
```

### WR-02: Audit append accepts zero values that fail strict round-trip

**File:** `src/jackagent/core/session.py:359-372`
**Issue:** `append_memory_delete` checks only `memory_units_deleted != 0`, so `False` or `0.0` passes despite the declared `int` type. The resulting JSONL record is later rejected by `_require_int` when `SessionStore.load` parses it, breaking strict audit round-trip and making the session unreadable.
**Fix:**
```python
if (
    isinstance(memory_units_deleted, bool)
    or not isinstance(memory_units_deleted, int)
    or memory_units_deleted != 0
):
    raise ValueError("memory_units_deleted must be integer zero for logical deletion")
```

## Info

### IN-01: Provider adapter ignores the typed invalidation reason

**File:** `src/jackagent/core/memory.py:802-812`
**Issue:** `MemoryClient.update_memory` accepts `MemoryInvalidationRequest`, whose `reason` field is defined in `memory_governance.py:42-44`, but the real provider adapter hardcodes `MEMORY_INVALIDATION_REASON`. This is behaviorally equivalent for the current default request, yet a non-default request would silently audit a different provider reason.
**Fix:** Use `reason=request.reason` when constructing `UpdateMemoryRequest`, or remove `reason` from the internal request type if it is intentionally fixed at the provider seam.

---

_Reviewed: 2026-12-28T07:24:48Z_
_Reviewer: the agent (gsd-code-reviewer)_
_Depth: quick_
