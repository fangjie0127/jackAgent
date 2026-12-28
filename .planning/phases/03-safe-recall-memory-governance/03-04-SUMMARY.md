---
phase: 03-safe-recall-memory-governance
plan: 04
subsystem: memory-governance
tags: [memory, deletion, hindsight, audit, cli]
requires:
  - 03-03
provides:
  - provider-backed logical one-memory invalidation
  - valid-only default governance list/search
  - logical memory_delete CLI and JSONL audit vocabulary
affects:
  - memory governance
  - session audit compatibility
tech-stack:
  added: []
  patterns:
    - project-owned provider seam
    - typed logical outcome vocabulary
    - strict audit round-trip validation
key-files:
  created: []
  modified:
    - src/jackagent/core/memory_governance.py
    - src/jackagent/core/memory.py
    - src/jackagent/core/session.py
    - src/jackagent/cli.py
    - tests/unit/fakes.py
    - tests/unit/test_memory_governance.py
    - tests/unit/test_session.py
decisions:
  - Use installed Hindsight update_memory invalidation instead of destructive document or Bank deletion.
  - Treat only provider responses with matching memory ID and exact invalidated state as successful mutation.
  - Filter default governance list/search explicitly to provider state valid.
metrics:
  duration: two-task execution with an orchestration commit boundary
  completed: 2026-12-28
  tasks: 2
  commits: 2
status: complete
plan_head_before: unknown-before-70fc9f7
plan_head_after: 74db935
actuals:
  tokens: unavailable-no-git-diff-per-orchestrator
  tasks: 2
  commits: 2
---

# Phase 3 Plan 4: Logical Memory Deletion Summary

Confirmed CLI deletion now removes one exact memory from active recall through installed Hindsight curation while preserving sibling memories and honestly disclosing the retained provider audit copy.

## Task Commits

| Task | Name | Commit |
| ---- | ---- | ------ |
| 1 | Add provider-backed logical invalidation and valid-only governance listing | `70fc9f7` |
| 2 | Wire honest logical-delete CLI output and audit vocabulary | `74db935` |

## Logical-Delete Semantics

- `MemoryDeleteState` is exactly `invalidated`, `already_invalidated`, `not_found`, `not_curatable`, `unsupported`, `unavailable`, and `failed`.
- The single-memory path calls only `update_memory`. It never calls `delete_document` or `delete_bank`.
- The provider-independent request carries state `invalidated` and stable reason `jackagent-user-delete`.
- The service resolves the target through source-aware Bank resolution and validates the caller-supplied memory ID.
- Before mutation, it rejects mismatched memory IDs and unknown curation states as malformed provider responses.
- An already-invalidated target returns `already_invalidated` without a second provider mutation.
- Update failures map 404 to `not_found`, 422 to `not_curatable`, and 405/501/not-implemented to `unsupported`; remaining provider errors use the conservative unavailable classification.
- Success requires the update response to carry the exact requested memory ID and exact state `invalidated`; otherwise the attempt is `failed` with `provider_response_malformed`.
- A malformed provider document ID is never emitted; it is suppressed as `None` and recorded with `provider_document_id_malformed`.
- Every logical outcome reports `memory_units_deleted = 0`.
- Default memory list and search explicitly request provider state `valid`, excluding invalidated memories and their provider total from ordinary recall governance views.

## CLI And Audit Behavior

- Confirmed `invalidated` success reports removal from active recall and states that the provider retains an audit copy.
- `already_invalidated` is idempotent success and uses the same active-recall disclosure without pretending to mutate the memory again.
- `not_found`, `not_curatable`, `unsupported`, `unavailable`, and `failed` render distinct stable failure language with sanitized stable reasons and exit ERROR.
- Physical-deletion success wording is not used on the logical path.
- Missing or declined confirmation causes neither provider mutation nor a governance audit Session.
- Governance-session creation remains before the provider call; the backend result is displayed before audit persistence handling.
- `memory_delete` JSONL accepts only the logical vocabulary and requires zero memory units for every outcome.
- `memory_delete` and `memory_purge` remain distinct record types and round-trip strictly through `SessionStore`.

## Verification Evidence

### Task 1

- RED: the new named tests initially failed because `MEMORY_INVALIDATION_REASON` and the logical invalidation API were not yet implemented.
- GREEN: 5 named logical-deletion/list tests passed.
- Scoped Ruff check passed.
- Scoped strict mypy passed.

### Task 2

- RED: 5 of 6 named CLI/audit tests failed before wiring; one existing parser test passed in its old physical-delete form.
- GREEN: all 7 named Task 2 checks passed under independent orchestrator verification.
- GREEN: independently verified 233-test Phase 3 scoped regression passed.
- GREEN: `ruff format --check src tests` passed.
- GREEN: `ruff check src tests` passed.
- Pre-handoff strict mypy on the seven scoped source/test modules passed.

## Deviations From Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking issue] Preserved fake compatibility for valid-only filtering**
- **Found during:** Task 2 full regression.
- **Issue:** An existing CLI fixture represented a valid fake memory without an explicit `state`; strict fake filtering excluded it and made memory search return no entries.
- **Fix:** `FakeHindsightClient.list_memories` treats an absent fake state as valid while still excluding explicit `invalidated` units for valid-only requests.
- **Files modified:** `tests/unit/fakes.py`
- **Commit:** included in `74db935`

## Threat Mitigations Applied

- **T-03-12:** logical-delete audits record only actual logical outcomes with zero deleted units; new physical `deleted` logical records fail closed.
- **T-03-13:** spoofed or malformed update success responses map to `failed/provider_response_malformed` instead of fabricated success.
- **T-03-14:** CLI explicitly discloses the provider-retained audit copy; provider-derived identifiers and reasons remain sanitized and bounded by the existing governance formatter.
- **T-03-15:** exact-memory deletion exercises only the update seam; regression coverage requires destructive call lists to remain empty.

## Known Stubs

None.

## Self-Check: PASSED

Summary file creation succeeded. The orchestrator supplied and independently verified Task Commits `70fc9f7` and `74db935`; no additional git inspection was run per orchestration instruction.
