---
phase: 03-safe-recall-memory-governance
reviewed: 2026-12-28T03:25:30Z
depth: standard
files_reviewed: 18
files_reviewed_list:
  - src/jackagent/core/memory.py
  - src/jackagent/core/memory_governance.py
  - src/jackagent/core/session.py
  - src/jackagent/core/events.py
  - src/jackagent/core/runner.py
  - src/jackagent/tools/memory.py
  - src/jackagent/cli.py
  - src/jackagent/ui/render.py
  - tests/unit/fakes.py
  - tests/unit/test_memory.py
  - tests/unit/test_memory_poisoning.py
  - tests/unit/test_tools_memory.py
  - tests/unit/test_runner.py
  - tests/unit/test_render.py
  - tests/unit/test_events.py
  - tests/unit/test_memory_governance.py
  - tests/unit/test_session.py
  - tests/unit/test_cli.py
findings:
  critical: 1
  warning: 6
  info: 3
  total: 10
  necessity: 0
status: issues_found
---

# Phase 03: Code Review Report

**Reviewed:** 2026-12-28T03:25:30Z
**Depth:** standard
**Files Reviewed:** 18
**Status:** issues_found

## Summary

The implementation adds a useful typed governance seam, preserves the untrusted-recall boundary in the tested poisoning cases, keeps memory risk/authorization static, and correctly gates declined/noninteractive destructive commands. Scoped tests, Ruff, formatting, and MyPy pass.

The main concern is the one-memory deletion flow: its pre-delete unit-count guard is not atomic with the destructive cascade. There are also provider-response and audit-edge cases that can turn malformed behavior into apparent success, leak unredacted provenance, or leave a completed mutation without its expected durable audit. The necessity reference was read; no necessity findings were substantiated.

## Critical Issues

### CR-01: One-memory deletion has a destructive check-then-delete race

**File:** `src/jackagent/core/memory.py:437-481`
**Severity:** Critical (BLOCKER)
**Category:** bug/security/data loss
**Issue:** `delete_memory` reads `memory_unit_count`, decides that the document has exactly one unit, and later calls the provider's cascading `delete_document`. The guard and deletion are separate backend operations. A concurrent/background change can make the deleted document contain multiple units; `memory_units_deleted != 1` is checked only after the irreversible delete. Thus sibling memories can be destroyed, while the result is merely `failed` and the output says “删除结果不一致” without acknowledging that extra units were actually deleted.
**Fix:**
```python
delete_response = delete_method(
    bank_id=self._bank_id,
    document_id=document_id,
    expected_memory_unit_count=1,
)
```
Use a provider-supported conditional/atomic delete or an immediately preceding provider-side dry-run guard that is part of the same operation. If the provider cannot make one-unit deletion atomic, return `unsupported` before any destructive call. If a mismatch is ever returned after mutation, use a distinct destructive-mismatch result/message that records how many units were actually removed.

## Warnings

### WR-01: Provider document IDs bypass target-ID validation and audit sanitization

**File:** `src/jackagent/core/memory.py:423-440`; `src/jackagent/core/session.py:586-611`; `src/jackagent/cli.py:606-615`
**Issue:** The memory ID is validated for emptiness, control characters, and length, but the provider-returned `document_id` only receives `.strip()` as a truthiness check. Its original untrimmed value is then used for API calls, stored verbatim in `memory_delete`, and printed by `sessions show`. Control characters, Unicode line separators, ANSI sequences, or oversized provider values can therefore cross into calls, durable audit, and terminal output even though CLI list rendering sanitizes the displayed document ID.
**Fix:**
```python
document_id = validate_document_id(_string_attr(memory_response, "document_id"))
```
Add a document-ID validator with the same nonempty/control/length constraints (while keeping memory and document ID types distinct). Return typed `unsupported`/`unavailable` for malformed IDs; do not write or display an unvalidated provider ID.

### WR-02: Malformed recall/reflect/list responses can be rendered as successful no-memory results

**File:** `src/jackagent/core/memory.py:336-348`, `523-526`, `380-405`
**Issue:** A successful HTTP response with missing/non-sequence recall results is converted into zero entries; the runtime then emits a normal `MemoryRecallRecord` with `hits=0`. A reflect response without `text` is mapped to `NO_MEMORIES_TEXT`. List validation rejects wrong Python types, but accepts a negative `total` and other semantically malformed page metadata, which the CLI displays as authoritative. These are provider-contract failures, not verified empty results.
**Fix:** Introduce explicit malformed-response handling shared by recall, reflect, and list. Return `None`/typed `unavailable` with a stable `provider_response_malformed` reason, record unsuccessful memory traces, and emit `memory_warning` where applicable. Validate `total >= 0` and distinguish a real empty/none `text` from a missing response field.

### WR-03: Reflect degradation is inferred from attacker-influenceable tool text

**File:** `src/jackagent/core/runner.py:1089-1093`, `1226-1237`
**Issue:** The runtime detects reflect unavailability by parsing the tool output and comparing it to the exact JSON sentinel. The reflected semantic output is derived from stored, untrusted memory. A poisoned memory can make the provider return exactly `{"ok":false,"error":"长期记忆服务不可用"}`, causing a legitimate reflect result to be marked failed, audited as failed, and followed by a false degradation warning.
**Fix:** Return a structured outcome from `MemoryService.reflect` (for example, `ReflectOutcome(state, text)`), and let `hindsight_reflect` encode both status and text in its tool payload. Make the runtime consume that typed status instead of content sniffing. If backward compatibility requires raw text, use a wrapper that cannot be confused with provider-derived content and an out-of-band status channel.

### WR-04: Governance display redacts only previews, not all untrusted provenance

**File:** `src/jackagent/cli.py:633-650`
**Issue:** `entry.text` is passed through `redact_string`, but memory ID, source, timestamp, and document ID are echoed directly. Those values come from provider items across a trust boundary; they are delimiter-sanitized and bounded, but a legacy/provider-controlled secret-shaped value or escape sequence in provenance can still be disclosed or alter the visual structure of CLI output. The same redaction asymmetry does not cover the governance formatter used by all fields.
**Fix:** Apply `redact_string` to every externally supplied rendered field after sanitization and bounded truncation, or route all fields through one redacted governance formatter. Add tests using secret-shaped and control-sequence-shaped provenance values.

### WR-05: A successful mutation can end with an unhandled audit-write failure

**File:** `src/jackagent/cli.py:1227-1234`, `1258-1265`; `src/jackagent/core/session.py:397-400`
**Issue:** The governance session is created before the destructive provider call, and `_audit_memory_*` writes immediately afterward. If session creation or JSONL append fails, the CLI does not emit the intended governance failure state; the append exception escapes as an unhandled filesystem error. The backend mutation may nevertheless have occurred, leaving neither a durable audit record nor an explicit “mutation happened, audit failed” result.
**Fix:**
```python
try:
    _audit_memory_delete(audit_session, result)
except OSError as exc:
    typer.echo(f"后端操作可能已完成，但审计写入失败：{exc}", err=True)
    raise typer.Exit(int(ExitCode.ERROR)) from exc
```
Do not translate this into “not deleted” or “not purged.” Report the provider state and audit failure separately and exit nonzero. Consider fsync/retry policy if the JSONL record is intended as durable audit evidence.

### WR-06: Audit reload accepts internally impossible delete states

**File:** `src/jackagent/core/session.py:501-510`, `586-611`
**Issue:** The parser validates field types and result literals but not state invariants. A `memory_delete` record with `result="deleted"` and `memory_units_deleted=0`, `999`, or a negative number reloads successfully. Since these records are the public audit representation of an irreversible mutation, the strict parser can legitimize inconsistent success claims.
**Fix:** Reject state-dependent combinations:
```python
if result == "deleted" and memory_units_deleted != 1:
    raise SessionError(...)
if result != "deleted" and memory_units_deleted != 0:
    raise SessionError(...)
```
Apply equivalent constraints to `purged`, and add malformed combinations to the parser tests.

## Info

### IN-01: Dead result-text helper remains in the memory module

**File:** `src/jackagent/core/memory.py:756-765`
**Issue:** `_result_texts` has no references in production or tests after structured-entry recall was introduced.
**Fix:** Remove `_result_texts`, or expose it intentionally if it remains a public compatibility helper.

### IN-02: Governance pagination bound is duplicated as a magic number

**File:** `src/jackagent/cli.py:1157-1159`, `1181-1183`; `src/jackagent/core/memory.py:37`
**Issue:** The CLI repeats `200` while `MAX_GOVERNANCE_LIMIT` already owns the governance invariant. Duplicate bounds can drift as commands evolve.
**Fix:** Import `MAX_GOVERNANCE_LIMIT` and use it in both command validators and error messages.

### IN-03: Regression tests omit key malformed-provider and destructive-race cases

**File:** `tests/unit/test_memory_governance.py:45-61`, `153-206`; `tests/unit/test_memory.py:220-360`
**Issue:** Existing tests cover normal one-unit deletion, static multi-unit refusal, typed transport failures, and boundary poisoning. They do not cover malformed document IDs, malformed recall/reflect/list payloads, secret-shaped provenance fields, state-inconsistent audit records, or a count changing between the delete guard and delete call.
**Fix:** Add focused service/CLI/Session tests for each failure state, including a client that reports `success=true` with `memory_units_deleted != 1` and a typed adapter contract for atomic one-unit deletion.

---

_Reviewed: 2026-12-28T03:25:30Z_
_Reviewer: the agent (gsd-code-reviewer)_
_Depth: standard_
