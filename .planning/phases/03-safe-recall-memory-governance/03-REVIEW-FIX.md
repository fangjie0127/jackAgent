---
phase: 03-safe-recall-memory-governance
fixed_at: 2026-12-28T03:37:12Z
review_path: .planning/phases/03-safe-recall-memory-governance/03-REVIEW.md
iteration: 1
findings_in_scope: 10
fixed: 10
skipped: 0
status: all_fixed
---

# Phase 03: Code Review Fix Report

**Fixed at:** 2026-12-28T03:37:12Z
**Source review:** `.planning/phases/03-safe-recall-memory-governance/03-REVIEW.md`
**Iteration:** 1

**Summary:**

- Findings in scope: 10
- Fixed: 10
- Skipped: 0

## Selected Atomic Delete Contract

The installed Hindsight client exposes `DocumentsApi.delete_document(bank_id, document_id)` only; it has no conditional argument such as `expected_memory_unit_count`. The implementation therefore selects the typed, non-destructive contract: one-memory deletion is `unsupported` with reason `one_memory_atomic_delete_unsupported`, and `delete_document` is never called for a one-unit target. The former check-then-delete guard and post-delete mismatch path were removed. A destructive-mismatch state is intentionally unreachable with the installed API because mutation cannot begin.

## Fixed Issues

### CR-01: One-memory deletion has a destructive check-then-delete race

**Files modified:** `src/jackagent/core/memory.py`, `tests/unit/test_memory_governance.py`
**Status:** fixed: requires human verification
**Applied fix:** Return typed `unsupported` before any destructive call because the installed API cannot enforce one-unit deletion atomically. Regression tests assert no `delete_document` call for one- or multi-unit documents and malformed document IDs never reach the destructive seam.

### WR-01: Provider document IDs bypass validation and audit sanitization

**Files modified:** `src/jackagent/core/memory.py`, `src/jackagent/cli.py`, `tests/unit/test_memory_governance.py`
**Applied fix:** Added `validate_document_id` with nonempty, surrounding-whitespace, nonprintable/control, and 256-character constraints. Recall/list malformed IDs map to `provider_response_malformed`; delete maps to `provider_document_id_malformed`. Durable governance display is sanitized and redacted.

### WR-02: Malformed provider responses render as successful empty results

**Files modified:** `src/jackagent/core/memory.py`, `src/jackagent/core/memory_governance.py`, `src/jackagent/core/runner.py`, `tests/unit/test_memory.py`, `tests/unit/test_memory_governance.py`, `tests/unit/test_runner.py`, `tests/unit/fakes.py`
**Applied fix:** Recall missing/non-sequence or malformed entries now returns an unavailable outcome with `provider_response_malformed`; the runtime records failure and emits a degradation warning. Reflect missing text returns typed malformed. List validates negative totals and pagination metadata and maps failures to the stable reason.

### WR-03: Reflect unavailable detection content-sniffs model-controllable text

**Files modified:** `src/jackagent/core/memory.py`, `src/jackagent/tools/memory.py`, `src/jackagent/core/runner.py`, `tests/unit/test_tools_memory.py`, `tests/unit/test_runner.py`
**Applied fix:** `MemoryService.reflect` now returns a structured `ReflectOutcome`; the tool wraps status and text in a versioned payload. Runtime consumes the typed status instead of comparing provider-derived text to the legacy sentinel. A regression test verifies attacker-shaped sentinel text remains successful.

### WR-04: Governance display redacts only previews

**Files modified:** `src/jackagent/cli.py`, `tests/unit/test_memory_governance.py`
**Applied fix:** Introduced one governance formatter that sanitizes and redacts external provenance, and applied it to IDs, source, timestamp, document IDs, bank/query values, details, operation IDs, and previews. Added secret-shaped and control-sequence tests.

### WR-05: Successful mutation can escape with unhandled audit-write failure

**Files modified:** `src/jackagent/cli.py`, `tests/unit/test_memory_governance.py`
**Applied fix:** Governance session creation and JSONL append failures are handled explicitly. The backend result is displayed first; audit persistence failure emits “后端操作可能已完成，但审计写入失败” and exits nonzero without rewriting the mutation result. Creation failure occurs before the backend call.

### WR-06: Audit reload accepts impossible delete/purge invariants

**Files modified:** `src/jackagent/core/session.py`, `src/jackagent/core/memory.py`, `tests/unit/test_session.py`, `tests/unit/test_memory_governance.py`
**Applied fix:** Delete reload requires exactly one unit for `deleted` and zero otherwise. Purge records reject embedded count fields inconsistent with the no-count purge schema. Provider purge now requires documented `success=true` and rejects impossible `deleted_count` values before reporting `purged`.

### IN-01: Dead result-text helper remains

**Files modified:** `src/jackagent/core/memory.py`
**Applied fix:** Removed `_result_texts`.

### IN-02: Governance pagination bound is duplicated

**Files modified:** `src/jackagent/cli.py`
**Applied fix:** Imported and reused `MAX_GOVERNANCE_LIMIT` in both validators and messages.

### IN-03: Regression tests omit key malformed-provider and destructive-race cases

**Files modified:** `tests/unit/fakes.py`, `tests/unit/test_memory.py`, `tests/unit/test_memory_governance.py`, `tests/unit/test_memory_poisoning.py`, `tests/unit/test_runner.py`, `tests/unit/test_session.py`, `tests/unit/test_tools_memory.py`
**Applied fix:** Added focused tests for malformed document IDs, malformed recall/reflect/list payloads, provenance redaction, impossible audit states, unsuccessful purge responses, audit-write/creation failures, atomic-delete refusal, and legacy reflect-sentinel collision.

## Verification

Verification ran in the main working tree:

- `pytest tests/unit/test_memory_governance.py tests/unit/test_memory_poisoning.py tests/unit/test_memory.py tests/unit/test_tools_memory.py tests/unit/test_events.py tests/unit/test_runner.py tests/unit/test_render.py tests/unit/test_session.py tests/unit/test_cli.py -q`: 229 passed.
- `ruff format --check src tests`: passed.
- `ruff check src tests`: passed.
- Strict mypy on all changed source/test modules: passed.

Changes are intentionally left unstaged and uncommitted.

---

_Fixed: 2026-12-28T03:37:12Z_
_Fixer: the agent (gsd-code-fixer)_
_Iteration: 1_
