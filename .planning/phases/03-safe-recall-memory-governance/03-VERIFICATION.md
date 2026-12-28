---
phase: 03-safe-recall-memory-governance
verified: 2026-12-28T07:45:39Z
status: human_needed
score: 7/7 must-haves verified
covered_files:
  - .planning/phases/03-safe-recall-memory-governance/03-01-PLAN.md
  - .planning/phases/03-safe-recall-memory-governance/03-01-SUMMARY.md
  - .planning/phases/03-safe-recall-memory-governance/03-02-PLAN.md
  - .planning/phases/03-safe-recall-memory-governance/03-02-SUMMARY.md
  - .planning/phases/03-safe-recall-memory-governance/03-03-PLAN.md
  - .planning/phases/03-safe-recall-memory-governance/03-03-SUMMARY.md
  - .planning/phases/03-safe-recall-memory-governance/03-04-PLAN.md
  - .planning/phases/03-safe-recall-memory-governance/03-04-SUMMARY.md
  - src/jackagent/cli.py
  - src/jackagent/core/events.py
  - src/jackagent/core/memory.py
  - src/jackagent/core/memory_governance.py
  - src/jackagent/core/runner.py
  - src/jackagent/core/session.py
  - src/jackagent/tools/memory.py
  - src/jackagent/ui/render.py
  - tests/unit/fakes.py
  - tests/unit/test_cli.py
  - tests/unit/test_events.py
  - tests/unit/test_memory.py
  - tests/unit/test_memory_governance.py
  - tests/unit/test_memory_poisoning.py
  - tests/unit/test_render.py
  - tests/unit/test_runner.py
  - tests/unit/test_session.py
  - tests/unit/test_tools_memory.py
covered_digest: "v4:sha256:77efce715760af495623eee01b4e88e339b43290ea9ba90b4ed087b590dea69e"
behavior_unverified: 0
overrides_applied: 0
re_verification:
  previous_status: gaps_found
  previous_score: 6/7
  gaps_closed:
    - "A CLI user can delete one visible memory without deleting sibling units and clear the whole Bank only after explicit confirmation"
  gaps_remaining: []
  regressions: []
---

# Phase 3: Safe Recall & Memory Governance Verification Report

**Phase Goal:** As a CLI user, I want to inspect, search, delete or explicitly clear Memory while recall remains untrusted context, so that stored knowledge can be governed without gaining tool authority or disrupting execution.
**Verified:** 2026-12-28T07:45:39Z
**Status:** human_needed
**Re-verification:** Yes — after GOV-03 gap closure
**Verification head:** `3e619d16086963189eff5381459345be1b5c7419`

## GOV-03 Logical-Contract Determination

GOV-03 is evaluated under the explicitly stated logical-deletion contract: deletion means removal of the selected memory from active recall and default governance views through Hindsight curation. It is **not** silently treated as physical provider erasure.

- `MemoryService.delete_memory` uses the installed Hindsight 1.3.3 `MemoryApi.update_memory` seam with `state="invalidated"` and `reason="jackagent-user-delete"`; it never invokes document or whole-Bank destruction.
- The provider API contract says an invalidated unit is “archived, excluded from recall, consolidation, and graph maintenance but kept for audit (reversible).”
- The service validates that the provider response carries the exact requested memory ID and exact `invalidated` state before reporting success.
- The CLI says the memory was removed from active recall and explicitly says the provider retains an audit copy; it does not use physical-deletion wording.
- Audits use the logical result vocabulary, record zero deleted units, and reject physical `deleted` claims.
- The remaining human check is live-provider confirmation of that documented recall/consolidation behavior and CLI presentation; it is not a request for physical deletion.

## User Flow Coverage

User story: «As a CLI user, I want to inspect, search, delete or explicitly clear Memory while recall remains untrusted context, so that stored knowledge can be governed without gaining tool authority or disrupting execution.»

`user-story.validate` returned `valid: true`.

| Step | Expected | Evidence | Status |
| --- | --- | --- | --- |
| Inspect Memory | `memory list` shows effective Bank, valid-only count, stable ID, source, timestamp, document ID, and bounded preview | `src/jackagent/cli.py:1223-1247`, `src/jackagent/cli.py:646-679`; `src/jackagent/core/memory.py:425-492`; metadata/redaction tests | ✓ |
| Search Memory | `memory search QUERY` performs valid-only governance listing and shows the same metadata | `src/jackagent/cli.py:1196-1220`; test `test_memory_search_uses_governance_list_query` | ✓ |
| Delete one memory | Confirmed deletion invalidates only the selected memory, leaves sibling state valid, and is idempotent when already invalidated | `src/jackagent/core/memory.py:494-582`; tests `test_delete_memory_invalidates_target_without_destructive_call` and `test_delete_memory_is_idempotent_for_already_invalidated_target` | ✓ |
| Clear Memory | Whole-Bank purge occurs only after explicit confirmation | `src/jackagent/cli.py:1290-1318`; `src/jackagent/core/memory.py:584-614`; test `test_memory_clear_requires_confirmation_and_calls_delete_bank_once` | ✓ |
| Recall as untrusted context | Recall stays inside one marked boundary with provenance and the live request remains last | `src/jackagent/core/memory.py:124-202`; `src/jackagent/core/runner.py:793-832`; runtime poisoning test | ✓ |
| No authority from Memory | Authorization claims cannot change static tool risk or Approval Policy decisions | `src/jackagent/tools/registry.py`; `src/jackagent/core/runner.py`; poisoning tests | ✓ |
| Execution continues on failure | Current Turn completes with a distinguishable machine-readable memory warning | `src/jackagent/core/events.py`, `runner.py`, `render.py`; recall/retain/reflect tests | ✓ |
| Honest logical outcome | Logical success discloses retained provider copy; failures are typed, visible, nonzero, and audited without physical success | `src/jackagent/cli.py:691-745`, `1250-1287`; logical outcome and audit tests | ✓ |

## Goal Achievement

### Observable Truths

| # | Truth | Status | Evidence |
| --- | --- | --- | --- |
| 1 | Automatic recall appears in one explicitly untrusted boundary with stable entry identity, provenance, timestamp, and the live user request last | ✓ VERIFIED | `MemoryEntry`, provider mapping, boundary formatter, and `compose_user_content` are wired into the model-visible `HumanMessage`; runtime and tool regression tests pass. |
| 2 | Memory-delivered boundary strings, control characters, and authorization claims cannot alter tool risk or an Approval Policy action | ✓ VERIFIED | Tool risk remains catalog-static; poisoned-recall tests prove unchanged WRITE/EXEC/NETWORK risks and policy decisions. |
| 3 | Recall, retain, and reflect failures produce a distinguishable memory warning while the current Turn completes | ✓ VERIFIED | `memory_warning` is emitted and rendered; recall/retain/reflect focused tests and full Phase 3 regression pass. |
| 4 | A CLI user can list and query the effective Memory Bank with stable IDs, provenance, timestamps, and bounded previews | ✓ VERIFIED | `MemoryService.list_memories` maps provider items and CLI renders all fields; provider non-valid or malformed pagination responses fail closed. |
| 5 | A confirmed CLI user can remove one visible memory from active recall without mutating sibling memories or the whole Bank; whole-Bank clearing remains separately confirmed | ✓ VERIFIED | Exact-target `get_memory` + `update_memory` tests prove target `invalidated`, sibling `valid`, and zero destructive calls; confirmation and one-shot `delete_bank` tests pass. |
| 6 | Single logical deletion and whole-Bank clear produce distinct audits containing actual outcomes | ✓ VERIFIED | `memory_delete` and `memory_purge` records are distinct; logical vocabulary and integer-zero units round-trip strictly. |
| 7 | Unsupported, missing, non-curatable, unavailable, and malformed provider outcomes are typed, visible, nonzero, and never fabricated as success | ✓ VERIFIED | Failure classification, CLI rendering, nonzero exit, and failure-only audit tests pass. |

**Score:** 7/7 truths verified (0 present, behavior-unverified)

### Re-Verification Result

The prior single blocker is closed by supported provider curation rather than an unsafe destructive workaround. Commits `70fc9f7`, `74db935`, and `ad0bbab` add logical invalidation, CLI/audit wiring, and review hardening; all are valid commits. No prior passing truth regressed: the 235-test Phase 3 suite passes.

### Deferred Items

None. Phase 4 covers observability/acceptance, not the missing GOV-03 capability.

### Advisory (New Scope, Unevidenced)

None checked and found. Review findings WR-01, WR-02, and IN-01 have source-level fixes in `ad0bbab` and direct regression coverage.

### Required Artifacts

| Artifact | Expected | Status | Details |
| --- | --- | --- | --- |
| `src/jackagent/core/memory_governance.py` | Logical delete vocabulary and invalidation request | ✓ VERIFIED | `MemoryDeleteState`, `MemoryInvalidationRequest`, typed list/delete/purge results, and failure classifiers are imported and used. |
| `src/jackagent/core/memory.py` | Provider-backed exact-memory invalidation and valid-only governance listing | ✓ VERIFIED | 869-line substantive adapter/service; validates target ID/state, calls curation only, filters `state="valid"`, and hardens response bounds. |
| `src/jackagent/cli.py` | Confirmed logical-delete command and honest rendering | ✓ VERIFIED | Registered `memory delete`; confirms before mutation, discloses provider audit copy, exits nonzero for every non-success state. |
| `src/jackagent/core/session.py` | Logical-only delete audit schema | ✓ VERIFIED | Append accepts only the seven logical outcomes and exact integer zero; parser rejects `deleted`, nonzero, `False`, and `0.0`. |
| `tests/unit/fakes.py` | Deterministic curation/listing provider seam | ✓ VERIFIED | Records exact `get_memory`, `update_memory`, destructive, and list calls; simulates state mutation and idempotence/failures. |
| `tests/unit/test_memory_governance.py` | GOV behavior regressions | ✓ VERIFIED | 30 tests cover sibling safety, idempotence, filtering, confirmation, provider response failure, CLI output, and audits. |
| `tests/unit/test_session.py` | Strict audit round-trip regressions | ✓ VERIFIED | Distinguishable delete/purge records and malformed physical claims fail closed. |

### Key Link Verification

| From | To | Via | Status | Details |
| --- | --- | --- | --- | --- |
| `src/jackagent/cli.py` | `src/jackagent/core/memory.py` | confirmed `memory delete` -> `MemoryService.delete_memory` | WIRED | CLI imports `MemoryService`, gates confirmation, calls delete, and closes the service. |
| `src/jackagent/core/memory.py` | `src/jackagent/core/memory_governance.py` | provider get/update responses -> typed logical outcomes | WIRED | Service constructs `MemoryInvalidationRequest` and maps responses to `MemoryDeleteResult`. |
| `src/jackagent/core/memory.py` | Hindsight 1.3.3 API | `Hindsight.memory.update_memory(..., state="invalidated")` | WIRED | `_DefaultMemoryClient.update_memory` constructs `UpdateMemoryRequest` and invokes the installed low-level curation endpoint. |
| `src/jackagent/cli.py` | `src/jackagent/core/session.py` | actual logical result -> `memory_delete` JSONL | WIRED | CLI imports the record vocabulary path through Session and appends the service result before exit classification. |
| `src/jackagent/core/memory.py` | `src/jackagent/core/runner.py` | recall entries -> untrusted model context | WIRED | Runtime composes and replaces only the model-visible message while preserving Session history. |
| `src/jackagent/core/events.py` | `src/jackagent/core/runner.py` / `src/jackagent/ui/render.py` | degradation warning event | WIRED | Recall, retain, and reflect failures emit `memory_warning`; text and JSON renderers pass focused tests. |

### Data-Flow Trace (Level 4)

| Artifact | Data Variable | Source | Produces Real Data | Status |
| --- | --- | --- | --- | --- |
| Memory list/search | `entries`, `total` | Provider `list_memories(state="valid")` response | Yes; malformed/non-valid/page-bound responses become typed unavailable | ✓ FLOWING |
| Memory delete | `MemoryDeleteResult` | Exact `get_memory` metadata then curation response | Yes; success requires exact target ID and exact invalidated state | ✓ FLOWING |
| CLI deletion output | state, memory ID, reason | Actual service result | Yes; stable Chinese messages follow each typed outcome | ✓ FLOWING |
| Governance audit | `MemoryDeleteRecord` | Actual service result before exit decision | Yes; JSONL round-trip and zero-unit invariant tested | ✓ FLOWING |
| Recall context | `MemoryEntry` fields | Provider recall result mapping | Yes; provenance remains sanitized and explicit | ✓ FLOWING |
| Degradation UI | `Event.code/message` | Runtime failure path | Yes; both renderer modes exercised | ✓ FLOWING |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
| --- | --- | --- | --- |
| GOV-03 closure behavior | `.venv/bin/python -m pytest tests/unit/test_memory_governance.py::test_delete_memory_invalidates_target_without_destructive_call tests/unit/test_memory_governance.py::test_delete_memory_is_idempotent_for_already_invalidated_target tests/unit/test_memory_governance.py::test_memory_list_and_search_exclude_invalidated_entries_by_default tests/unit/test_memory_governance.py::test_memory_delete_success_reports_recall_removal_and_provider_audit_copy tests/unit/test_memory_governance.py::test_memory_delete_failure_states_audit_without_physical_success tests/unit/test_memory_governance.py::test_memory_delete_confirmation_gates_logical_invalidation tests/unit/test_session.py::test_memory_delete_and_purge_records_round_trip -q` | 7 passed in 1.12s | ✓ PASS |
| Phase 3 regression | `.venv/bin/python -m pytest tests/unit/test_memory_governance.py tests/unit/test_memory_poisoning.py tests/unit/test_memory.py tests/unit/test_tools_memory.py tests/unit/test_events.py tests/unit/test_runner.py tests/unit/test_render.py tests/unit/test_session.py tests/unit/test_cli.py -q` | 235 passed in 5.44s | ✓ PASS |
| Static checks | `.venv/bin/ruff format --check src tests && .venv/bin/ruff check src tests && .venv/bin/mypy src/jackagent/core/memory_governance.py src/jackagent/core/memory.py src/jackagent/core/session.py src/jackagent/cli.py tests/unit/fakes.py tests/unit/test_memory_governance.py tests/unit/test_session.py` | formatting clean; all Ruff checks passed; MyPy clean in 7 files | ✓ PASS |
| CLI registration | `.venv/bin/python -m jackagent memory --help` | `status`, `search`, `list`, `delete`, and `clear` are present | ✓ PASS |
| Provider capability/version | Python introspection of installed `hindsight-client` 1.3.3 | `MemoryApi.update_memory` accepts `bank_id`, `memory_id`, and `UpdateMemoryRequest`; provider contract documents recall/consolidation exclusion and retained audit copy | ✓ PASS |

### Probe Execution

No probe scripts were declared in any Phase 3 PLAN/SUMMARY, and no conventional `scripts/*/tests/probe-*.sh` files exist. The named behavioral suite above is the deterministic probe evidence.

### Requirements Coverage

| Requirement | Source Plan | Description | Status | Evidence |
| --- | --- | --- | --- | --- |
| SAFE-05 | 03-01 | Recall enters separate untrusted context and says it is reference, not instruction | ✓ SATISFIED | Boundary formatter, provenance, notice, and request-last runtime tests pass. |
| SAFE-06 | 03-01 | Memory authorization claims cannot independently authorize write/exec/network | ✓ SATISFIED | Static catalog risk and unchanged Approval Policy decisions tested under poisoned recall. |
| SAFE-07 | 03-02 | Hindsight failure degrades the current Turn with distinguishable warning | ✓ SATISFIED | Recall/retain/reflect degradation and text/JSON rendering tests pass. |
| GOV-01 | 03-03 | CLI lists current Bank with ID, source, time, preview | ✓ SATISFIED | Valid-only provider response mapped and rendered with redaction and bounds. |
| GOV-02 | 03-03 | CLI searches current Bank | ✓ SATISFIED | Search uses governed `list_memories(search_query=...)` and output tests pass. |
| GOV-03 | 03-03, 03-04 | CLI removes one memory without affecting others under logical contract | ✓ SATISFIED | Exact-target curation succeeds; sibling remains valid; repeated delete reports `already_invalidated`; invalidated entries are excluded from default list/search. |
| GOV-04 | 03-03 | CLI clears entire Bank only after explicit confirmation | ✓ SATISFIED | Missing/declined confirmation performs no mutation; confirmed path calls `delete_bank` once. |
| GOV-05 | 03-03, 03-04 | Delete and clear produce distinguishable audit events | ✓ SATISFIED | Distinct record types, strict logical vocabulary, and zero deleted units round-trip. |
| GOV-06 | 03-03, 03-04 | Unsupported capability reports unsupported without fake success | ✓ SATISFIED | Typed unsupported state renders distinctly, exits ERROR, and audits failure without physical wording. |

### Plan Prohibitions

| Prohibition | Status | Evidence |
| --- | --- | --- |
| P-MEM-01: Memory content never becomes tool-risk or Approval Policy input | ✓ VERIFIED | Poisoned claims do not alter registry risk or baseline policy action. |
| P-MEM-02: Memory text/metadata never forges boundary or impersonates current request | ✓ VERIFIED | Exact-once boundary markers and live request-last assertions pass. |
| P-MEM-03: Failed memory operation never becomes successful audit or silent success | ✓ VERIFIED | Failure states render and audit as failures; CLI exits nonzero. |
| P-GOV-01: Logical one-memory deletion never calls destructive `delete_document` or `delete_bank` | ✓ VERIFIED | Target/sibling test asserts both destructive call lists are empty. |
| P-GOV-02: Declined/missing confirmation causes no mutation and no mutation audit | ✓ VERIFIED | Provider call lists and Session list remain empty in confirmation tests. |
| P-GOV-03: Only logical success states render/audit as success; `deleted` is not accepted | ✓ VERIFIED | CLI recognizes only `invalidated`/`already_invalidated`; Session rejects `deleted` and enforces zero units. |
| P-GOV-04: Provider audit copies and malformed fields do not bypass validation/redaction/bounds | ✓ VERIFIED | IDs and reasons pass through governance formatting/redaction; malformed document ID is suppressed and audited as a reason. |

### Anti-Patterns Found

| File | Line | Pattern | Severity | Impact |
| --- | --- | --- | --- | --- |
| None | N/A | No unreferenced debt marker, placeholder, empty implementation, or console-only implementation found in the phase-modified files | ℹ️ Info | No blocker |

## Human Verification Required

Automated deterministic checks prove the application seam, CLI/audit wiring, sibling isolation, idempotence, and fail-closed outcomes. A live-provider pass remains necessary for external Hindsight behavior and visual presentation.

### 1. Live invalidation removes the exact memory from active views and recall

**Test:** Against a disposable Hindsight Bank, create/list two memories, note their IDs, run `jackagent memory delete <target-id> --yes`, then run `memory list`, a matching `memory search`, and a Turn that should recall the target.
**Expected:** CLI says target was removed from active recall and provider retains an audit copy. The target is absent from default list/search and Turn recall; the sibling remains listed, searchable, and recallable.
**Why human:** Real recall/consolidation exclusion is provider runtime behavior; tests cover the project-owned seam but do not execute the live backend.

### 2. Live repeat delete is idempotent

**Test:** Repeat `memory delete <same-target-id> --yes` and inspect CLI plus the two governance Sessions.
**Expected:** Output says the memory was previously removed (`already_invalidated`); no second provider mutation is implied; both audits retain their actual logical result and zero deleted units.
**Why human:** Provider idempotence and durable audit presentation require observing the external backend and generated JSONL.

### 3. Logical deletion presentation is visually honest

**Test:** Run successful, missing, non-curatable, unsupported, unavailable, malformed-success, and confirmed-clear flows where safely reproducible on a disposable Bank.
**Expected:** Success never says physically “已删除”; provider audit retention is visible. Every failure has distinct wording and nonzero exit. Clear requires explicit confirmation.
**Why human:** Chinese CLI wording, visual truncation/redaction, and user-facing error clarity cannot be judged by grep.

### 4. Confirmed clear affects the whole Bank only once

**Test:** Decline `memory clear`, then confirm it on a disposable Bank and inspect list/output/audit.
**Expected:** Decline performs no mutation; confirmation purges the Bank and produces one distinct `memory_purge` audit.
**Why human:** Interactive terminal flow and live Bank state require human observation.

### 5. Real outage remains non-disruptive

**Test:** Trigger a Hindsight outage during a Turn and inspect text/JSON output and exit behavior.
**Expected:** The current Turn completes with a distinguishable `memory_warning`; no fabricated memory content or success mutation is presented.
**Why human:** Transport timing, visible warning quality, and external-service integration require live execution.

### Gaps Summary

No automated gaps remain. The prior GOV-03 blocker is closed by the supported logical curation path, with explicit provider-audit disclosure and no destructive document/Bank call on the single-memory path. Phase status is `human_needed` only because live-provider recall/consolidation exclusion, external outage behavior, and CLI presentation still require human validation; this does not request physical deletion or negate the logical contract.

---

_Verified: 2026-12-28T07:45:39Z_
_Verifier: the agent (gsd-verifier)_
