---
phase: 04-memory-observability-behavioral-acceptance
plan: 01
subsystem: memory
tags: [memory, observability, audit, session-jsonl, trace, hindsight]

requires:
  - phase: 03-memory-governance
    provides: MemoryRetainOutcome/MemoryRecall surfaces, Session memory_retain/memory_recall records, Bank identity, untrusted recall injection
provides:
  - RetentionDecision.candidate_count with per-path counting semantics and derived retained/discarded counts
  - MemoryRetainOutcome candidate_count/retained_count/discarded_count including partial counts on unavailable writes
  - MemoryRecall provenance_entries/provenance_missing/provenance_available properties (source+timestamp completeness rule)
  - MemoryRetainRecord additive fields candidate_count, retained_count, discarded_count, outcome, reason with MEMORY_RETAIN_OUTCOMES vocabulary
  - MemoryRecallRecord additive fields provenance_available, provenance_missing
  - Session/trace parity for retention and provenance metrics including rejected and unavailable retention audit records
  - hindsight_retain payload exposing chars and candidate/retained/discarded counts on ok, rejected, and unavailable branches
  - tests/unit/test_memory_observability.py OBS-02/OBS-03 proof suite (9 tests) with reusable CliRunner harness
affects: [04-02-memory-doctor-decomposition, 04-03-behavioral-acceptance]

actuals:
  tokens: 29000
  basis: touched
  tasks: 3
  commits: 3

tech-stack:
  added: []
  patterns:
    - "Additive JSONL metric fields: defaulted dataclass fields last, optional parser reads with defaults, serializer always writes new metric keys and omits reason/operation_id when absent"
    - "Trace/Session metric parity: every new metric is forwarded to both the Session append and the tracer.record call"
    - "Counting at the single decision point: plan_retention owns candidate semantics; outcomes only propagate counts"

key-files:
  created:
    - tests/unit/test_memory_observability.py
  modified:
    - src/jackagent/core/memory_retention.py
    - src/jackagent/core/memory.py
    - src/jackagent/core/session.py
    - src/jackagent/core/runner.py
    - src/jackagent/tools/memory.py
    - tests/unit/test_runner.py
    - tests/unit/test_tools_memory.py

key-decisions:
  - "Candidate counting defined once in plan_retention: whole normalized input counts 1 on empty/too_long/credential/remember/model/raw_debug paths; the durable path counts each non-empty stripped sentence chunk entering evaluation, including oversized and non-durable chunks"
  - "RetentionDecision.retained_count/discarded_count are derived properties over facts and candidate_count so counts cannot disagree"
  - "Rejected and unavailable retention now append Session memory_retain records with additive outcome fields (flagged assumption A-OBS-02B adopted); unavailable trace spans carry the same partial counts as the Session record"
  - "Zero-hit recall reports provenance_available true / provenance_missing 0 and never emits a memory_warning (P-04-05)"
  - "Audit surfaces carry only counts, stable REASON_* codes, bank, and operation IDs; the rejected text never enters Session, trace, or tool payloads (P-04-02)"

patterns-established:
  - "Additive metric evolution for memory Session records with old-line round-trip fixtures pinned in tests"
  - "CLI-bound memory observability test harness (CliRunner + FakeHindsightClient + ScriptedChatModel + session/trace JSONL readers) reused by later phase plans"

requirements-completed: [OBS-02, OBS-03]

coverage:
  - id: D1
    description: "OBS-02 accepted retention: candidate/retained/discarded counts and final write size audited end to end through the CLI into Session JSONL and trace spans, with per-path candidate semantics and old-line compatibility"
    requirement: OBS-02
    verification:
      - kind: unit
        ref: "tests/unit/test_memory_observability.py::test_retention_metrics_are_audited"
        status: pass
      - kind: unit
        ref: "tests/unit/test_memory_observability.py::test_plan_retention_counts_candidates_per_path"
        status: pass
      - kind: unit
        ref: "tests/unit/test_memory_observability.py::test_memory_retain_record_round_trips_old_and_new_lines"
        status: pass
    human_judgment: false
  - id: D2
    description: "OBS-03 recall audit: provenance availability (source+timestamp completeness), provenance gaps, zero-hit recall reported as normal, parity across Session and trace, historical recall lines still load"
    requirement: OBS-03
    verification:
      - kind: unit
        ref: "tests/unit/test_memory_observability.py::test_recall_metrics_and_provenance_are_audited"
        status: pass
      - kind: unit
        ref: "tests/unit/test_memory_observability.py::test_zero_hit_recall_is_not_degraded"
        status: pass
      - kind: unit
        ref: "tests/unit/test_memory_observability.py::test_memory_recall_record_round_trips_old_and_new_lines"
        status: pass
    human_judgment: false
  - id: D3
    description: "OBS-02 failure outcomes: rejected and unavailable retention audited in Session with typed outcome, stable reason code, and counts without content leakage; hindsight_retain payload exposes counts on ok/rejected/unavailable"
    requirement: OBS-02
    verification:
      - kind: unit
        ref: "tests/unit/test_memory_observability.py::test_rejected_retention_is_audited_without_content"
        status: pass
      - kind: unit
        ref: "tests/unit/test_memory_observability.py::test_unavailable_retention_is_audited_with_partial_counts"
        status: pass
      - kind: unit
        ref: "tests/unit/test_memory_observability.py::test_hindsight_retain_payload_exposes_retention_counts"
        status: pass
      - kind: unit
        ref: "pytest tests/unit/test_memory.py tests/unit/test_tools_memory.py tests/unit/test_runner.py tests/unit/test_session.py tests/unit/test_cli.py -q (194 passed)"
        status: pass
    human_judgment: false

duration: 14min
completed: 2026-12-28
status: complete
---

# Phase 4 Plan 01: Memory Observability Metrics Summary

Retention candidate/retained/discarded counts and recall provenance availability are now audited across Session JSONL, trace spans, and the hindsight_retain tool payload, with historical Session lines still loading.

## Performance
- **Duration:** 14min
- **Started:** 2026-12-28T12:13:39Z
- **Completed:** 2026-12-28T12:27:45Z
- **Tasks:** 3
- **Files modified:** 8

## Accomplishments
- OBS-02: every retain attempt now audits candidate_count, retained_count, discarded_count, final write chars, and a typed outcome (accepted/rejected/unavailable) with stable reason codes in Session JSONL, trace spans, and the model-triggered hindsight_retain payload.
- OBS-03: every recall injection now audits Bank, hit count, injected size, provenance_available, and provenance_missing; zero-hit recall is reported as normal and never warns.
- Trace memory spans carry the same metric fields as their Session records (parity), including rejected/unavailable retention.
- Historical Session JSONL lines without the new fields still load with defaulted values, proven by old-line round-trip fixtures.

## Task Commits
1. **Task 1: End-to-end retention metrics — accepted path audited** - `e193c80` (feat)
2. **Task 2: Recall provenance availability metrics** - `ffe81a4` (feat)
3. **Task 3: Rejected and unavailable retention audited — typed outcomes without content** - `3cd7d04` (feat)

**Plan metadata:** pending (docs commit follows this SUMMARY)

## Files Created/Modified
- `tests/unit/test_memory_observability.py` (new) — 9-test OBS-02/OBS-03 proof suite driving the real CLI with FakeHindsightClient/ScriptedChatModel, asserting Session JSONL, trace JSONL, and tool payloads
- `src/jackagent/core/memory_retention.py` — candidate_count on RetentionDecision with per-path semantics; derived retained/discarded counts
- `src/jackagent/core/memory.py` — MemoryRetainOutcome metric fields (including partial counts on mid-loop provider failure); MemoryRecall provenance properties
- `src/jackagent/core/session.py` — MEMORY_RETAIN_OUTCOMES vocabulary, validated append_memory_retain/append_memory_recall parameters, defaulted parser reads, additive serializer keys
- `src/jackagent/core/runner.py` — forwards retention and provenance metrics to Session and trace; rejected/unavailable branches now append Session records
- `src/jackagent/tools/memory.py` — hindsight_retain payloads expose chars and the three counts on all three branches
- `tests/unit/test_runner.py`, `tests/unit/test_tools_memory.py` — regression assertions migrated to the additive audit contract

## Decisions Made
- Candidate semantics follow the plan's research assumption A2: whole-input counts 1 for early rejects, remember, model, and raw_debug paths; the durable path counts every non-empty stripped sentence chunk entering evaluation (oversized and non-durable chunks included as evaluated-and-discarded candidates).
- retained_count/discarded_count on RetentionDecision are derived properties rather than stored fields, making count drift impossible.
- Rejected and unavailable retention became Session audit records per flagged assumption A-OBS-02B (research open question 1); unavailable trace spans also carry the partial counts so the named test contract ("outcome 'unavailable' in both Session record and trace with retained_count 1, discarded_count 1") and the must-have Session/trace parity truth both hold.
- All audit fields carry counts, stable REASON_* codes, bank IDs, and operation IDs only — no rejected or secret content (P-04-02), asserted by test_rejected_retention_is_audited_without_content and test_hindsight_retain_payload_exposes_retention_counts.

## Deviations from Plan

**1. [Rule 3 - Blocking] Missing Python environment bootstrapped**
- **Found during:** Task 1 verification
- **Issue:** `.venv/` and `uv` were absent from the machine, so every plan verify command (`.venv/bin/python`, `.venv/bin/ruff`, `.venv/bin/mypy`) failed with exit 127.
- **Fix:** Installed uv 0.14.0 (the project's documented toolchain per `.python-version`/CI) and ran `uv sync --locked`, recreating the exact locked environment (Python 3.12.16 per uv.lock). No package versions were chosen by hand.
- **Files modified:** none in the repo (environment only)
- **Verification:** full quick suite green; baseline consistency with 04-RESEARCH.md's verified runs
- **Commit:** n/a

**2. [Rule 1 - Bug] Same-second Session file ordering made positional selection flaky**
- **Found during:** Task 2/3 tests
- **Issue:** Two sessions created within the same second sort nondeterministically by filename suffix, so `session_files[0]`/`[1]` could map to the wrong invoke and fail assertions intermittently (observed as a red run).
- **Fix:** Tests capture the session-file list between invokes and select the newly appeared file instead of positional indexes.
- **Files modified:** tests/unit/test_memory_observability.py
- **Verification:** suite green across repeated runs
- **Commit:** `ffe81a4`, `3cd7d04`

**3. [Rule 1 - Contract migration] Five pre-existing regression tests pinned the old behavior this plan deliberately changes**
- **Found during:** Task 3 verification
- **Issue:** `test_runner.py` asserted the unavailable branch writes no Session record, and three `test_tools_memory.py` tests used exact-dict payload equality without the new count keys — all five went red once Task 3's intended behavior landed.
- **Fix:** Updated the assertions to the new additive contract (unavailable retention appends a MemoryRetainRecord with outcome/counts; payloads include chars and the three counts). No production behavior was altered to satisfy the old tests.
- **Files modified:** tests/unit/test_runner.py, tests/unit/test_tools_memory.py
- **Verification:** 194 regression tests pass
- **Commit:** `3cd7d04`

**Total deviations:** 3 auto-fixed (1 blocking-environment, 2 test-contract). **Impact:** none on shipped behavior; the additive audit contract is fully proven by tests.

## Issues Encountered
None beyond the deviations above.

## User Setup Required
None - no external service configuration required. Note for the operator: the local toolchain (uv 0.14.0 + `.venv` from `uv sync --locked`) was bootstrapped during this plan because it was missing on this machine.

## Next Phase Readiness
- `tests/unit/test_memory_observability.py` harness (CliRunner + fakes + JSONL readers + `_FailOnNthRetain` wrapper) is ready for 04-02 (doctor decomposition, OBS-01/OBS-04) and 04-03 (VAL acceptance) to extend.
- MemoryService outcomes now carry full metric fields, which 04-02's diagnostic snapshot can surface directly.
- Full plan verification green: 207 quick-suite tests, ruff format/check clean, strict mypy clean on all six scoped files.

---
*Phase: 04-memory-observability-behavioral-acceptance*
*Completed: 2026-12-28*
