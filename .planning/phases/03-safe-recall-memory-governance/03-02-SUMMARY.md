---
phase: 03-safe-recall-memory-governance
plan: "02"
subsystem: memory
tags: [memory, degradation, events, renderer, reliability]

requires:
  - phase: 02-stable-memory-identity
    provides: MemoryService seam, Hindsight failure outcomes, retention safety
  - phase: 03-safe-recall-memory-governance
    provides: Safe provenance-bearing recall and shared memory formatter
provides:
  - memory_warning EventType and EventFactory.memory_warning
  - Stable recall, reflect, and retain degradation event codes
  - Nonfatal Hindsight degradation paths with TextRenderer and JSON event parity
affects: [03-03-memory-governance, phase-4-memory-observability]

actuals:
  tokens: 2600
  tasks: 1
  commits: 1

tech-stack:
  added: []
  patterns:
    - Provider unavailability becomes a typed event while the Turn keeps its original outcome
    - Semantic tool-failure payloads are classified at the runtime event boundary
    - Stable degradation codes remain identical across text and JSON output

key-files:
  created: []
  modified:
    - src/jackagent/core/events.py
    - src/jackagent/core/runner.py
    - src/jackagent/ui/render.py
    - tests/unit/test_events.py
    - tests/unit/test_render.py
    - tests/unit/test_runner.py

key-decisions:
  - "Use one EventFactory.memory_warning method with code and message fields instead of adding renderer-specific provider errors."
  - "Classify hindsight_reflect's existing unavailable JSON payload at the tool-event boundary so both the public tool payload and runtime failure state stay consistent."
  - "Emit the retain warning after the existing turn_end event so Turn completion remains observable before degradation reporting."

patterns-established:
  - "memory_warning carries a stable operation code plus concise Hindsight unavailability message."
  - "Degradation warnings are additive events and never replace the underlying tool result, memory trace, or Turn outcome."

requirements-completed: [SAFE-07]

coverage:
  - id: D1
    description: Automatic recall failure emits memory_recall_degraded before the model stream and the Turn still ends normally without a recall audit.
    requirement: SAFE-07
    verification:
      - kind: unit
        ref: tests/unit/test_runner.py::test_run_turn_recall_failure_yields_memory_warning_and_completes
        status: pass
    human_judgment: false
  - id: D2
    description: Automatic retention failure emits memory_retain_degraded after turn_end without appending a retain success record.
    requirement: SAFE-07
    verification:
      - kind: unit
        ref: tests/unit/test_runner.py::test_run_turn_retain_failure_yields_memory_warning_after_turn_end
        status: pass
    human_judgment: false
  - id: D3
    description: Model-triggered reflect failure preserves its JSON error payload while runtime and session audit record the tool result as failed and emit memory_reflect_degraded.
    requirement: SAFE-07
    verification:
      - kind: unit
        ref: tests/unit/test_runner.py::test_reflect_failure_yields_memory_warning_and_completes
        status: pass
    human_judgment: false
  - id: D4
    description: Text mode renders the stable warning code and message; JSON mode serializes the same memory_warning event unchanged.
    requirement: SAFE-07
    verification:
      - kind: unit
        ref: tests/unit/test_render.py::test_text_renderer_renders_memory_warning
        status: pass
      - kind: unit
        ref: tests/unit/test_render.py::test_json_renderer_serializes_memory_warning
        status: pass
    human_judgment: false

duration: 22min
completed: 2026-12-28
status: complete
plan_head_before: a12ab83
plan_head_after: c04a3e3
---

# Phase 3 Plan 2: Safe Recall Memory Governance Summary

**Typed, nonfatal Hindsight degradation events for recall, reflect, and retain, with stable codes and text/JSON output parity.**

## Performance

- **Duration:** 22 min
- **Started:** 2026-12-28T01:31:47Z
- **Completed:** 2026-12-28T01:53:41Z
- **Tasks:** 1/1
- **Files modified:** 6

## Accomplishments

- Added `memory_warning` to the public event vocabulary and `EventFactory.memory_warning` using the existing event code/message fields.
- Added stable `memory_recall_degraded`, `memory_reflect_degraded`, and `memory_retain_degraded` codes.
- Automatic recall failure now yields its warning before the model stream, leaves model input unchanged, records no successful recall audit, and still reaches `turn_end`.
- Automatic retention unavailability still records an unsuccessful memory trace and now emits its warning after `turn_end` without appending a retain audit.
- Model-triggered `hindsight_reflect` unavailable JSON remains unchanged while its runtime tool result and Session tool audit are marked unsuccessful, followed by `memory_reflect_degraded`.
- TextRenderer displays the warning with its stable code; JsonRenderer continues serializing every event, so both output modes expose the same machine-readable signal.

## Task Commits

| Task | Name | Commit | Files |
| ---- | ---- | ------ | ----- |
| 1 | Make Hindsight degradation observable without failing the Turn | `c04a3e3` | `src/jackagent/core/events.py`, `src/jackagent/core/runner.py`, `src/jackagent/ui/render.py`, `tests/unit/test_events.py`, `tests/unit/test_render.py`, `tests/unit/test_runner.py` |

## Verification Evidence

- **TDD RED:** The targeted new regression suite failed with 6 failures before implementation: absent `memory_warning` vocabulary/factory, missing recall/retain warning events, reflect unavailable still reported a successful tool result, and missing text warning rendering. JSON serialization also failed because the factory did not yet exist.
- **Tracer end-to-end gate:** `.venv/bin/python -m pytest tests/unit/test_runner.py tests/unit/test_render.py tests/unit/test_events.py tests/unit/test_tools_memory.py -q` passed (`48 passed`). This includes all four exact plan verification cases.
- **Renderer/output parity:** Text warning test and JSON serialization test passed.
- **Changed-file lint/format:** `.venv/bin/ruff format --check` and `.venv/bin/ruff check` passed for all six changed modules/tests.
- **Scoped strict types:** `.venv/bin/mypy` passed for all changed production and test modules.
- **Plan command evidence:** The four exact runner/renderer verification cases from the plan were included in the final green tracer suite after the last implementation adjustment.

## Safety Verification

- Recall failure emits a warning and completes the Turn without creating a `MemoryRecallRecord`.
- Retention unavailability emits a warning after Turn completion without creating a `MemoryRetainRecord`.
- Reflect unavailable output remains the original `{"ok": false, "error": "长期记忆服务不可用"}` JSON payload; both its event and Session `ToolResultRecord` are unsuccessful.
- Failed memory paths do not fabricate successful memory audits (`P-MEM-03` verified).
- Tool risks, Approval Policy, approval decisions, and automatic retention rejected/accepted semantics were not changed.
- Programming-error handling was not widened: the runtime only recognizes the existing typed unavailable reflect JSON payload and does not convert arbitrary exceptions into degradation warnings.
- No packages were installed or replaced (`T-03-SC`); the locked Hindsight client remained unchanged (`T-03-04` mitigation tested through the existing client seam).

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Corrected reflect unavailable success-state mismatch**

- **Found during:** Task 1 RED verification
- **Issue:** `hindsight_reflect` already returned a semantic unavailable JSON error, but the runtime treated that ToolMessage as successful in `tool_call_end` and the Session audit.
- **Fix:** Classified the exact unavailable reflect payload at the event boundary, preserving the payload while marking both the event and Session result unsuccessful, then queued the stable warning after `tool_call_end`.
- **Files modified:** `src/jackagent/core/runner.py`, `tests/unit/test_runner.py`
- **Verification:** `test_reflect_failure_yields_memory_warning_and_completes` passed in the final tracer suite.
- **Committed in:** `c04a3e3`

**2. [Rule 2 - Missing coverage] Added event vocabulary regression coverage**

- **Found during:** Task 1 RED phase
- **Issue:** The plan's file list did not include `tests/unit/test_events.py`, although it added a public EventType and factory method.
- **Fix:** Extended the existing all-event factory test to assert `memory_warning`, its stable fields, and sequence continuity.
- **Files modified:** `tests/unit/test_events.py`
- **Verification:** Included in the final 48-test tracer suite.
- **Committed in:** `c04a3e3`

## Out-of-Scope Notes

- Governance list, search, delete, clear, confirmation, and delete/purge JSONL records were not implemented; they remain scoped to plan `03-03`.
- `MemoryService` provider exception classification, retry behavior, approval policy, tool risk catalog, and Hindsight dependency versions were intentionally unchanged.
- Recalled memory content and provenance formatting were not changed in this plan.
- The retain warning is deliberately the final streamed event after the existing `turn_end`; it is additive and does not alter Turn success, Session conversation history, or memory trace outcome.
- Planning documents and STATE.md were not committed by this executor, per orchestrator instruction.

## Known Stubs

None.

## Threat Flags

None beyond the planned provider/runtime-to-event-stream degradation surface.

---
*Phase: 03-safe-recall-memory-governance*
*Plan: 02*
*Completed: 2026-12-28*

## Self-Check: PASSED

- Summary file exists at the required phase path.
- Orchestrator confirmed task commit `c04a3e3`; per instruction, no git operation was retried to re-derive repository state.
- Final changed-module test, lint/format, and strict type checks passed before the orchestrator commit.
