---
phase: 03-safe-recall-memory-governance
plan: "03"
subsystem: memory
tags: [memory, governance, cli, audit, session-jsonl]

requires:
  - phase: 03-safe-recall-memory-governance
    provides: safe provenance-bearing recall and typed memory degradation
  - phase: 02-stable-memory-identity
    provides: source-aware Memory Bank resolution and Hindsight client seam
provides:
  - typed Memory governance list/search results with stable IDs, provenance, timestamps, bounded previews, and redaction
  - guarded one-memory deletion that refuses multi-unit document cascade
  - explicit confirmed whole-Bank purge
  - distinct memory_delete and memory_purge Session JSONL audit records
  - typed unsupported, unavailable, not-found, failed, and purged/deleted mutation states
affects: [phase-4-memory-observability, memory-doctor-reporting]

tech-stack:
  added: []
  patterns:
    - Hindsight capability failures map to typed unsupported or unavailable states
    - destructive CLI mutations use explicit confirmation and dedicated governance Sessions
    - one-memory deletion resolves memory-unit ID to parent document and requires exactly one unit

key-files:
  created:
    - src/jackagent/core/memory_governance.py
    - tests/unit/test_memory_governance.py
  modified:
    - src/jackagent/core/memory.py
    - src/jackagent/core/session.py
    - src/jackagent/cli.py
    - tests/unit/fakes.py
    - tests/unit/test_session.py

decisions:
  - "Search is governed list/query inspection through list_memories, not semantic recall."
  - "One-memory deletion resolves to its parent document and refuses deletion when memory_unit_count is not exactly one."
  - "Whole-Bank clearing is a single confirmed delete_bank call with no document-level fallback."
  - "Every attempted confirmed mutation is audited in a dedicated memory-governance Session; declined or missing confirmation mutates nothing and audits nothing."

requirements-completed: [GOV-01, GOV-02, GOV-03, GOV-04, GOV-05, GOV-06]

actuals:
  tokens: 16000
  tasks: 3
  commits: 3

commits: 3
plan_head_before: c04a3e3
plan_head_after: b26a06a

duration: approximately 40 minutes across executor continuations
completed: 2026-12-28
status: complete
---

# Phase 03 Plan 3: Memory Governance and Distinct Mutation Audit Summary

**Governed Memory Bank list/search, guarded one-memory deletion, explicitly confirmed Bank clearing, and distinct typed Session JSONL mutation audits.**

## Performance

- **Tasks:** 3/3
- **Duration:** approximately 40 minutes across executor continuations
- **Started:** 2026-12-28
- **Completed:** 2026-12-28
- **Commits:** 3
- **Files created/modified:** 7

## Accomplishments

- Added `memory list` and changed `memory search` to Hindsight governance list/query inspection. Both expose the effective Bank, total/shown counts, stable memory IDs, source, timestamp, document ID when useful, and sanitized bounded previews. Governance previews are redacted through the existing credential-redaction helper.
- Added `memory delete MEMORY_ID [--yes]`. The service resolves the visible memory-unit ID to its parent document, refuses multi-unit documents before any delete call, and deletes only an exact one-unit document by its document ID.
- Added malformed-ID guards for empty, blank, control-character, and over-length memory IDs before any backend call.
- Added `memory clear [--yes]` with explicit confirmation. The confirmed path invokes `delete_bank` exactly once; there is no document-level fallback.
- Added typed results for available, unsupported, unavailable, not-found, inconsistent-delete, deleted, and purged states. Only backend success maps to `deleted` or `purged`; unsupported and unavailable paths cannot imply success.
- Added distinct frozen `MemoryDeleteRecord` and `MemoryPurgeRecord` types, dedicated Session append methods, JSON types `memory_delete` and `memory_purge`, strict field/literal validation, and reload round-trips.
- Wired attempted confirmed mutations into dedicated governance Sessions with model `memory-governance`. Declined and missing confirmation cause no backend mutation and no mutation audit record.
- Added recording and injectable capability failures to the test Hindsight seam without installing or replacing packages.

## Task Commits

| Task | Name | Commit | Key Files |
| ---- | ---- | ------ | --------- |
| 1 | End-to-end list and governance-query inspection | `bed58b3` | `memory_governance.py`, `memory.py`, `cli.py`, `fakes.py`, `test_memory_governance.py`, `test_cli.py` |
| 2 | Delete exactly one visible memory with explicit unsupported states | `47205fb` | `memory_governance.py`, `memory.py`, `cli.py`, `fakes.py`, `test_memory_governance.py` |
| 3 | Wire explicit Bank clearing and distinct mutation audits | `b26a06a` | `memory_governance.py`, `memory.py`, `session.py`, `cli.py`, `fakes.py`, `test_memory_governance.py`, `test_session.py` |

## Verification Evidence

### Task 1 — list/search

- **RED:** All four new governance tests failed while the commands and typed list contract were absent.
- **GREEN:** The exact four-case suite passed.
- **Tracer integration gate:** 143 tests passed across governance, memory, memory tools, and CLI suites.
- Confirmed governed search records one backend list/query call and preserves the existing compatibility strings.

### Task 2 — safe one-memory delete

- **RED:** The task suite failed collection because `MemoryDeleteResult` did not yet exist.
- **GREEN:** The exact five-case suite passed, including sibling protection, unsupported behavior, confirmation gating, and unsafe-ID rejection.
- Affected memory and CLI regression: 152 tests passed.

### Task 3 — clear and distinct audits

- **RED:** Governance and Session suites failed collection because `MemoryDeleteRecord` and `MemoryPurgeRecord` did not yet exist.
- **GREEN:** The exact five-case suite passed.
- **Phase-scoped regression:** 216 tests passed across governance, poisoning, memory, memory tools, events, runner, renderer, Session, and CLI suites.
- Confirmed missing and declined confirmation produce no backend calls and no governance Sessions.
- Confirmed delete and purge audits are distinct, persist their actual result states, and reload through `SessionStore`.
- The orchestrator independently re-ran and confirmed the exact five-test suite, the 216-test phase-scoped regression, Ruff format, and Ruff check after commit `b26a06a`.

### Static checks

- Changed-file Ruff checks passed at every task boundary.
- Final global Ruff format and Ruff check passed.
- Scoped strict MyPy passed for all Task 2 and Task 3 implementation/test files.

## Safety Verification

- **P-GOV-01:** A document containing more than one memory unit returns `unsupported` with `document_contains_multiple_units` and performs zero delete calls.
- **P-GOV-02:** Missing noninteractive confirmation and declined interactive confirmation are no-ops: no backend mutation and no mutation audit Session.
- **P-GOV-03:** Only a successful delete maps to `deleted` and only a successful `delete_bank` maps to `purged`. Not-found, unsupported, unavailable, and inconsistent outcomes exit nonzero after audit and are never rendered as success.
- **P-GOV-04:** Governance output is bounded after delimiter sanitization and additionally redacted before display; full legacy memory content is not dumped.
- Memory and document IDs remain distinct; exact validated memory IDs are used for lookup, while CLI display uses sanitized values.
- The effective Bank continues to come from source-aware `MemoryService.bank_identity`, preserving Phase 2 behavior.
- No package was installed or replaced; the locked Hindsight client seam remained unchanged.

## Deviations from Plan

### Test-only strengthening

1. **Noninteractive confirmation coverage**
   - **Found during:** Task 2 and Task 3 confirmation implementation.
   - **Issue:** The initial confirmation test covered declined and confirmed paths but did not directly assert the noninteractive missing-confirmation exit contract.
   - **Fix:** Added explicit USAGE, no-backend-call, and no-audit assertions for missing confirmation.
   - **Files modified:** `tests/unit/test_memory_governance.py`
   - **Verification:** Included in the exact five-case suites.

2. **Governed compatibility tests**
   - **Found during:** Task 1 tracer gate.
   - **Issue:** Existing CLI search tests still supplied semantic-recall fixtures after `memory search` intentionally changed to governed list/query.
   - **Fix:** Updated those tests to governed list fixtures while preserving the existing result-prefix and no-results compatibility strings.
   - **Files modified:** `tests/unit/test_cli.py`
   - **Verification:** Tracer suite passed with 143 tests.

3. **Strict audit parser coverage**
   - **Found during:** Task 3 RED test construction.
   - **Issue:** The requested strict literal and optional-field validation required broader explicit malformed-record cases.
   - **Fix:** Added invalid delete and purge cases for strings, booleans-as-integers, unknown result literals, wrong optional types, and required-field omissions.
   - **Files modified:** `tests/unit/test_session.py`
   - **Verification:** Exact Task 3 suite and phase-scoped regression passed.

## Environmental Full-Suite Limitation

The executor attempted the plan-level full suite before the final orchestrator handoff. It produced:

- `1469 passed, 3 failed, 13 errors`
- All 13 errors and one failure were caused by sandbox-denied local loopback server binds (`PermissionError: [Errno 1] Operation not permitted`).
- Two Office E2E failures were external Office integration/environment failures outside the Task 3 implementation files.
- Global MyPy also reported missing optional `langfuse` imports; scoped strict MyPy for all changed files passed.

The escalated full-suite rerun was deliberately not retried after the permission flow was interrupted, and the orchestrator instructed not to retry git or full-suite operations. Completion is based on the exact five-test suite, 216-test phase-scoped regression, global Ruff checks, scoped strict MyPy, and the orchestrator's independent post-commit verification. The full-suite and global MyPy environment limitations remain documented for the phase gate.

## Requirements Coverage

- **GOV-01:** Governed list exposes stable IDs, source, timestamp, document ID, total/shown, bounded preview, and effective Bank.
- **GOV-02:** Search uses one governed list/query call and preserves compatibility strings.
- **GOV-03:** One-memory deletion refuses sibling cascade and deletes only an exact one-unit document.
- **GOV-04:** Whole-Bank clearing uses one confirmed `delete_bank` call.
- **GOV-05:** Delete and purge audits have distinct public record types, JSON types, formatting, and SessionStore reload behavior.
- **GOV-06:** Unsupported and unavailable capabilities have typed failure states, nonzero CLI exits, failure audits, and no fabricated success.

## Known Stubs

None.

## Threat Flags

None beyond the planned destructive-mutation and provider-capability surfaces. The planned STRIDE mitigations T-03-06 through T-03-11 and T-03-SC were implemented or verified as described above.

## Self-Check: PASSED

- Required summary file exists at `.planning/phases/03-safe-recall-memory-governance/03-03-SUMMARY.md`.
- Task commits `bed58b3`, `47205fb`, and `b26a06a` were confirmed by the orchestrator.
- Exact five-test suite and 216-test phase-scoped regression were independently confirmed after Task 3.
- No git operation was retried and this summary was not committed.
