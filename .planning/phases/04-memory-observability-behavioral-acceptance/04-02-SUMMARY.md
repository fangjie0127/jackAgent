---
phase: 04-memory-observability-behavioral-acceptance
plan: 02
subsystem: memory
tags: [memory, observability, doctor, diagnostics, hindsight, backward-compat, cli]

requires:
  - phase: 04-memory-observability-behavioral-acceptance
    plan: 01
    provides: "tests/unit/test_memory_observability.py harness (CliRunner + FakeHindsightClient + ScriptedChatModel), retention/provenance metric fields on MemoryService outcomes"
  - phase: 02-memory-identity
    provides: "BankIdentity/BANK_SOURCE_LABELS three-source identity resolution consumed by the Bank 身份 row"
  - phase: 03-memory-governance
    provides: "MemoryListResult states and classify_provider_failure 405/501/NotImplemented vocabulary consumed by the capability probe"
provides:
  - "jackagent.core.memory.GovernanceProbeState / GovernanceAdapterState typed capability vocabularies (runtime_proven/unsupported/unknown; adapter_supported/unsupported/unknown)"
  - "jackagent.core.memory.MemoryCapabilityReport (list_search, destructive, detail) frozen snapshot"
  - "jackagent.core.memory.MemoryDiagnostics (connection, bank, bank_identity, capabilities) frozen snapshot"
  - "jackagent.core.memory.MemoryService.diagnose() read-only diagnostic snapshot — one safe limit-1 list probe, no destructive probing"
  - "CLI doctor rows: Bank 身份, Hindsight 服务, Bank 状态, 治理能力, Memory 降级 (additive after the legacy 长期记忆 check, warn-only degradation)"
  - "tests/unit/test_memory_observability.py OBS-01 doctor/decomposition test group and OBS-04 backward-compat regression pins (8 new tests)"
affects: [04-03-behavioral-acceptance]

actuals:
  tokens: 41000
  basis: touched
  tasks: 3
  commits: 3

tech-stack:
  added: []
  patterns:
    - "One service snapshot consumed by many CLI rows: doctor builds one MemoryService, reads diagnose(), renders five additive _Check rows, closes in finally"
    - "Honest capability states: runtime proof only from a safe limit-1 list probe; destructive operations classified by adapter introspection and labeled adapter-supported-not-proven"
    - "Warn-only degradation: unreachable Hindsight renders WARN rows and never changes doctor exit semantics"

key-files:
  created: []
  modified:
    - src/jackagent/core/memory.py
    - src/jackagent/cli.py
    - tests/unit/test_cli.py
    - tests/unit/test_memory_observability.py

key-decisions:
  - "diagnose() runs the safe limit-1 list probe only when the connection check succeeds; an unreachable service reports list_search=unknown without probing — runtime proof is impossible without connectivity and the extra probe would be wasted (OBS-01 honesty)"
  - "Capability failure details carry the stable reason codes from the existing governance classification (provider_capability_unsupported / provider_unavailable) rather than raw exception text, matching the memory list/search CLI detail convention (P-04-08)"
  - "destructive capability state comes from client-adapter introspection (update_memory/delete_bank callables) and renders as adapter-supported but not proven online; no destructive call is ever made from diagnose (P-04-01, T-04-05/T-04-06)"
  - "Doctor builds the MemoryService once for the whole memory section and shares it between the legacy 长期记忆 check and the five new rows, preserving one-connection behavior and the error-only exit rule"
  - "When memory is disabled, doctor constructs no service: the legacy 未启用 line stays and Bank 身份 resolves offline via resolve_bank_with_source while the other four rows render 未启用（未检查）"

patterns-established:
  - "diagnose()-snapshot + additive _Check rows pattern for future doctor dimensions"
  - "Counting-factory monkeypatch to prove a CLI flag skips MemoryService construction entirely"

requirements-completed: [OBS-01, OBS-04]

coverage:
  - id: D1
    description: "OBS-01 service layer: MemoryService.diagnose() returns an honest snapshot (connection, Bank identity with source label, Bank state, typed governance capability states) without destructive probing or raise"
    requirement: OBS-01
    verification:
      - kind: unit
        ref: "tests/unit/test_memory_observability.py::test_diagnose_reports_connection_bank_identity_and_capabilities"
        status: pass
      - kind: unit
        ref: "tests/unit/test_memory_observability.py::test_diagnose_classifies_unsupported_and_unknown_capabilities"
        status: pass
      - kind: unit
        ref: "tests/unit/test_memory_observability.py::test_diagnose_survives_unreachable_service"
        status: pass
    human_judgment: false
  - id: D2
    description: "OBS-01 CLI layer: doctor renders the unchanged legacy 长期记忆 line first plus Bank 身份, Hindsight 服务, Bank 状态, 治理能力, Memory 降级 rows; unreachable Hindsight is warn-only with a success exit; disabled memory renders 未启用（未检查） with offline Bank 身份"
    requirement: OBS-01
    verification:
      - kind: unit
        ref: "tests/unit/test_memory_observability.py::test_doctor_reports_separate_memory_states"
        status: pass
      - kind: unit
        ref: "tests/unit/test_memory_observability.py::test_doctor_memory_degradation_is_warn_only"
        status: pass
      - kind: unit
        ref: "tests/unit/test_memory_observability.py::test_doctor_memory_disabled_rows_are_unchecked"
        status: pass
    human_judgment: false
  - id: D3
    description: "OBS-04 backward compatibility: memory status/search vocabulary, legacy doctor wording/position, and --no-memory skip-memory behavior pinned by regression tests that fail on future copy or behavior drift"
    requirement: OBS-04
    verification:
      - kind: unit
        ref: "tests/unit/test_memory_observability.py::test_memory_cli_surface_remains_backward_compatible"
        status: pass
      - kind: unit
        ref: "tests/unit/test_memory_observability.py::test_no_memory_flag_skips_memory_service_construction"
        status: pass
      - kind: unit
        ref: "pytest tests/unit/test_memory_observability.py tests/unit/test_memory_governance.py tests/unit/test_stable_memory_identity.py tests/unit/test_cli.py -q (147 passed)"
        status: pass
    human_judgment: false

duration: 6min
completed: 2026-12-28
status: complete
---

# Phase 4 Plan 02: Memory Doctor Decomposition Summary

MemoryService.diagnose() now exposes one honest snapshot — connection, effective Bank identity, Bank state, and typed governance capability states — which doctor renders as five additive rows after the unchanged legacy 长期记忆 check, with warn-only degradation and the OBS-04 CLI surface pinned by regression tests.

## Performance
- **Duration:** 6min
- **Started:** 2026-12-28T12:32:54Z
- **Completed:** 2026-12-28T12:39:12Z
- **Tasks:** 3
- **Files modified:** 4

## Accomplishments
- OBS-01: `MemoryService.diagnose()` returns a frozen `MemoryDiagnostics` snapshot (connection, bank, bank_identity, capabilities) that never raises and never calls destructive operations; capability support is typed as runtime_proven/unsupported/unknown (list/search, proven by one safe limit-1 list probe) and adapter_supported/unsupported/unknown (destructive ops, introspection only).
- OBS-01: doctor prints the existing combined 长期记忆 check first, unchanged, then Bank 身份 (offline-resolved bank + source label), Hindsight 服务, Bank 状态, 治理能力, and Memory 降级 as separate rows; unreachable Hindsight renders WARN rows and doctor still exits success.
- OBS-04: `--no-memory`, memory status, memory search, and the legacy doctor line are pinned verbatim by named regression tests, including a counting-factory proof that `--no-memory` constructs no MemoryService and records no recall/retain backend calls.
- Plan verification green: 211 tests across observability/memory/governance/identity/CLI/runner, ruff format + check clean on src and tests, strict mypy clean on all four scoped files.

## Task Commits
1. **Task 1: MemoryService.diagnose() — one honest diagnostic snapshot with typed capability states** - `e7857a7` (feat)
2. **Task 2: Additive doctor checks — identity, service, Bank state, capability, degradation as separate rows** - `85a3a5f` (feat)
3. **Task 3: Backward-compat regression — --no-memory, memory status, memory search, doctor vocabulary** - `5dfa04a` (test)

**Plan metadata:** pending (docs commit follows this SUMMARY)

## Files Created/Modified
- `src/jackagent/core/memory.py` — GovernanceProbeState/GovernanceAdapterState aliases, MemoryCapabilityReport and MemoryDiagnostics frozen dataclasses, MemoryService.diagnose() + _probe_capabilities/_destructive_adapter_state (reuse check_connection/check_bank/bank_identity and the list_memories state classification)
- `src/jackagent/cli.py` — _check_memory gains an optional shared-service parameter; new _governance_capability_check, _memory_diagnostic_checks, _memory_section_checks; doctor appends the five rows after the legacy check via one shared service closed in finally
- `tests/unit/test_cli.py` — _StubMemoryService extended with bank_identity and diagnose() so the autouse stub keeps every existing doctor test green against the new seam
- `tests/unit/test_memory_observability.py` — 8 new tests: 3 diagnose classification tests, 3 doctor row tests, 2 OBS-04 backward-compat regressions (including the counting MemoryService factory)

## Decisions Made
- The capability list probe runs only when check_connection succeeds; with the service unreachable, diagnose reports list_search=unknown without probing (runtime proof is impossible offline, and the extra call would be wasted) — this is what makes the doctor 治理能力 row honestly render 未确认/WARN when Hindsight is down.
- Capability detail strings carry the stable governance reason codes (provider_capability_unsupported / provider_unavailable) plus sanitized connection detail text, matching the existing memory list/search failure-detail convention; no raw secret-bearing text (P-04-05/T-04-08).
- Doctor's Bank 身份 row always renders from offline identity resolution, so it stays informative even when the service is unreachable or memory is disabled.
- The five new rows are appended after the legacy check with the existing OK/WARN/FAIL rendering and error-only exit rule untouched — degradation never fails doctor (Pitfall 6).

## Deviations from Plan

**1. [Rule 1 - Test fixture migration] `_StubMemoryService` in tests/unit/test_cli.py extended with `bank_identity` and `diagnose()`**
- **Found during:** Task 2 implementation
- **Issue:** test_cli.py's autouse `stub_memory` fixture replaces `cli_module.MemoryService` with `_StubMemoryService`, which lacked the diagnose seam doctor now consumes — every existing doctor test would have crashed with AttributeError and failed its exit-code expectations.
- **Fix:** Added `bank_identity` (BankIdentity over the stub's resolved bank) and a `diagnose()` returning a MemoryDiagnostics built from the stub's own check_connection/check_bank, mirroring the real service semantics (unreachable connection, unknown bank). No production behavior was altered to satisfy tests.
- **Files modified:** tests/unit/test_cli.py
- **Verification:** all 92 test_cli.py tests pass unchanged
- **Commit:** `85a3a5f`

**2. [Plan scope note] tests/unit/fakes.py needed no change**
- **Found during:** Task 1
- **Issue:** The plan listed fakes.py for a `fail_list` failure-injection attribute "if no equivalent injection exists".
- **Fix:** `fail_list_memories` already exists and raises after recording the call — the equivalent injection — so the fake was reused unchanged.
- **Files modified:** none
- **Verification:** 405/501/NotImplemented/generic-failure classifications proven through the existing attribute
- **Commit:** n/a

**Total deviations:** 1 auto-fixed fixture migration + 1 no-op scope note. **Impact:** none on shipped behavior; the OBS-01/OBS-04 contracts are fully proven by tests.

## Issues Encountered
None beyond the deviations above. No authentication gates occurred. No production backward-compat break was exposed by the Task 3 regression suite (the plan's contingency for fixing cli.py was not needed).

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- `tests/unit/test_memory_observability.py` now covers OBS-01..OBS-04 and its harness (CliRunner + counting/failure-injected FakeHindsightClient + `_patch_doctor_probes` + `_memory_doctor_lines`) is ready for 04-03 to extend for VAL-01..VAL-06.
- `MemoryService.diagnose()` is available as the single diagnostic entry point if 04-03 acceptance tests need effective memory state without touching doctor rendering.
- Full plan verification green: 211 scoped tests, ruff format/check clean, strict mypy clean on the four scoped files.

---
*Phase: 04-memory-observability-behavioral-acceptance*
*Completed: 2026-12-28*

## Self-Check: PASSED

All 4 modified files exist; task commits e7857a7 / 85a3a5f / 5dfa04a and metadata commits 546b3b0 / 6636569 are ancestors of HEAD; all 8 named tests collected in tests/unit/test_memory_observability.py; coverage block validated by uat.classify-coverage (missing_block: false, all_auto_covered: true).
