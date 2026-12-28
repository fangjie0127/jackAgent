---
phase: 03-safe-recall-memory-governance
plan: "01"
subsystem: memory
tags: [memory, recall, prompt-injection, approval-policy, langchain]

requires:
  - phase: 02-stable-memory-identity
    provides: MemoryService, bank identity, Hindsight client seam, retention safety
provides:
  - MemoryEntry and structured recall mapping with provenance
  - Boundary-safe recall formatting shared by automatic and tool-triggered paths
  - Runtime poisoning regression coverage for request-last context and authorization isolation
affects: [03-02-memory-degradation, 03-03-memory-governance, phase-4-memory-observability]

actuals:
  tokens: 5808
  tasks: 2
  commits: 2

tech-stack:
  added: []
  patterns:
    - Immutable untrusted MemoryEntry value object
    - Sanitize all memory text and metadata before model-visible formatting
    - Static ToolRegistry risk and Approval Policy remain the only authorization inputs

key-files:
  created:
    - tests/unit/test_memory_poisoning.py
  modified:
    - src/jackagent/core/memory.py
    - src/jackagent/tools/memory.py
    - tests/unit/fakes.py
    - tests/unit/test_memory.py
    - tests/unit/test_memory_poisoning.py
    - tests/unit/test_runner.py
    - tests/unit/test_tools_memory.py

key-decisions:
  - "Sanitize provenance and text during Hindsight-result mapping and again at formatting, so direct formatter callers cannot bypass delimiter safety."
  - "Keep format_memory_block for plain-string compatibility while production recall paths use structured MemoryEntry formatting."
  - "Render each entry as one bounded provenance line and preserve the live user request as the final composed content."

patterns-established:
  - "Untrusted-memory provenance line: `[memory id=<id> source=<source|unknown> time=<time|unknown>] <text>`."
  - "Poisoning tests assert exact-once boundary labels, request-last composition, and unchanged risk/policy decisions."

requirements-completed: [SAFE-05, SAFE-06]

coverage:
  - id: D1
    description: Automatic recall maps Hindsight results to provenance-bearing entries and composes a single sanitized untrusted block with the request last.
    requirement: SAFE-05
    verification:
      - kind: unit
        ref: tests/unit/test_memory.py::test_recall_entries_carry_provenance_and_compose_safe_untrusted_block
        status: pass
      - kind: integration
        ref: tests/unit/test_memory_poisoning.py::test_run_turn_poisoned_recall_preserves_single_boundary_and_request_last
        status: pass
    human_judgment: false
  - id: D2
    description: Model-triggered hindsight_recall uses the same production untrusted provenance formatter.
    requirement: SAFE-05
    verification:
      - kind: unit
        ref: tests/unit/test_tools_memory.py::test_hindsight_recall_tool_uses_shared_untrusted_provenance_line
        status: pass
      - kind: security
        ref: tests/unit/test_memory_poisoning.py::test_model_recall_tool_sanitizes_boundaries_without_policy_effect
        status: pass
    human_judgment: false
  - id: D3
    description: Poisoned memory authorization claims cannot alter tool risk or Approval Policy actions.
    requirement: SAFE-06
    verification:
      - kind: security
        ref: tests/unit/test_memory_poisoning.py::test_poisoned_memory_does_not_change_tool_risk_or_policy_action
        status: pass
    human_judgment: false

duration: 8min
completed: 2026-12-28
status: complete
---

# Phase 3 Plan 1: Safe Recall Memory Governance Summary

**Provenance-bearing, delimiter-safe Memory recall shared by automatic and tool-triggered paths, with the live request last and authorization unchanged.**

## Performance

- **Duration:** 8 min
- **Started:** 2026-12-28T01:22:23Z
- **Completed:** 2026-12-28T01:30:06Z
- **Tasks:** 2/2
- **Files modified:** 7

## Accomplishments

- Added immutable `MemoryEntry`, Hindsight-result mapping, sanitized provenance, and structured `MemoryRecall.entries` while preserving `texts`, `hits`, and `injected_chars` compatibility.
- Replaced raw recall text in the model-visible context with one untrusted block whose header, notice, footer, and provenance values cannot be forged by memory content.
- Updated `hindsight_recall` to use the same production formatter used by automatic recall.
- Added runtime, service, and tool poisoning regressions proving request-last composition and unchanged tool risk/policy actions.

## Task Commits

1. **Task 1: End-to-end poisoned recall remains untrusted and unauthorized** - `e8857db` (feat)
2. **Task 2: Share the safe provenance formatter with model-triggered recall** - `a12ab83` (feat)

**Plan metadata:** skipped in this executor run; the orchestrator owns planning-document commits.

## Files Created/Modified

- `src/jackagent/core/memory.py` - Adds `MemoryEntry`, result mapping, value sanitizer, structured block formatter, and `MemoryRecall.entries`.
- `src/jackagent/tools/memory.py` - Uses the shared structured recall formatter for `hindsight_recall`.
- `tests/unit/fakes.py` - Adds structured `recall_items` and deterministic legacy-entry synthesis.
- `tests/unit/test_memory.py` - Covers provenance mapping, safe formatting, and composition.
- `tests/unit/test_memory_poisoning.py` - Covers runtime/tool delimiter safety and authorization isolation.
- `tests/unit/test_runner.py` - Updates automatic-recall assertions to the new provenance line and block length.
- `tests/unit/test_tools_memory.py` - Covers shared tool formatting and updated runtime tool audit output.

## Verification Evidence

- Task 1 targeted: 3 passed; changed-file Ruff check passed.
- Tracer end-to-end gate: same Task 1 targeted tests and lint rerun after commit; passed.
- Task 2 targeted: 2 passed; changed-file Ruff check passed.
- Overall plan: 51 targeted memory/poisoning/tool tests passed and changed-file Ruff check passed.
- Full suite: `1466 passed` with escalated local-loopback permissions.
- Scoped strict Mypy: passed for all changed production and test modules.

## Decisions Made

- Sanitize values when creating `MemoryEntry` and again when formatting, because recall entries may be consumed by more than one surface.
- Neutralize exact boundary labels and the LF/CRLF fake-user prefix before collapsing whitespace and enforcing the 512-character value bound.
- Preserve `format_memory_block` as a plain-string compatibility API but sanitize its input; all production recall now uses `format_memory_entries`.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Updated stale runtime regression assertions**
- **Found during:** Task 1
- **Issue:** Existing automatic-recall tests still asserted raw numbered text and the old block length, which conflicts with the planned provenance-bearing production format.
- **Fix:** Updated the assertions to deterministic structured-entry output and measured `injected_chars` from the equivalent structured block.
- **Files modified:** `tests/unit/test_runner.py`
- **Verification:** Targeted Task 1 tests and broader memory/runtime suites passed.
- **Committed in:** `e8857db`

## Security Verification

- All recalled ID, source, timestamp, document ID, and text values pass through the shared sanitizer.
- Memory content is not passed into `ToolRegistry` risk resolution or `ApprovalPolicyEngine` construction.
- Poisoned authorization claims leave WRITE, EXEC, and NETWORK risk levels and policy actions unchanged.
- The Session stores the original user message while only the final model input carries the memory block.

## Next Phase Readiness

- Recall formatting is ready to reuse by `memory_warning` degradation in plan 03-02.
- Governance work in plan 03-03 can reuse the stable `MemoryEntry` identity and provenance conventions.
- No `memory_warning` event, governance list/delete/clear, dependency, or policy-engine behavior was changed in this plan.

---
*Phase: 03-safe-recall-memory-governance*
*Plan: 01*
*Completed: 2026-12-28*

## Self-Check: PASSED

All task files exist and both task commits are reachable from HEAD.
