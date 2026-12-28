---
phase: 03-safe-recall-memory-governance
verified: 2026-12-28T06:49:22Z
status: gaps_found
score: 6/7 must-haves verified
covered_files:
  - .planning/phases/03-safe-recall-memory-governance/03-01-PLAN.md
  - .planning/phases/03-safe-recall-memory-governance/03-01-SUMMARY.md
  - .planning/phases/03-safe-recall-memory-governance/03-02-PLAN.md
  - .planning/phases/03-safe-recall-memory-governance/03-02-SUMMARY.md
  - .planning/phases/03-safe-recall-memory-governance/03-03-PLAN.md
  - .planning/phases/03-safe-recall-memory-governance/03-03-SUMMARY.md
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
covered_digest: "v4:sha256:d964655b5b569c4b79b1d594a403b54f95a26d50c8d7a2bc87216dfb41adc071"
behavior_unverified: 0
overrides_applied: 0
gaps:
  - truth: "A CLI user can delete one visible memory without deleting sibling units."
    status: failed
    reason: >
      GOV-03 is not satisfied. MemoryService.delete_memory performs a nondestructive
      get_memory lookup and then deliberately returns unsupported with
      one_memory_atomic_delete_unsupported before any destructive call. This safely
      prevents sibling cascade and correctly satisfies GOV-06, but it does not provide
      one-memory deletion. The provider limitation may be intentional to avoid an unsafe
      check-then-delete race; it still leaves the phase goal and ROADMAP success
      criterion 2 partially unmet.
    artifacts:
      - path: src/jackagent/core/memory.py
        issue: "delete_memory unconditionally returns an unsupported result after target lookup."
    missing:
      - "A provider-backed one-memory mutation with atomic one-unit semantics, plus a successful CLI path and successful memory_delete audit result."
      - "An explicit, separately accepted roadmap override if this limitation is intentionally excluded from the phase outcome."
---

# Phase 3: Safe Recall & Memory Governance Verification Report

**Phase Goal:** As a CLI user, I want to inspect, search, delete or explicitly clear Memory while recall remains untrusted context, so that stored knowledge can be governed without gaining tool authority or disrupting execution.
**Verified:** 2026-12-28T06:49:22Z
**Status:** gaps_found
**Re-verification:** No — initial verification after the MVP goal was reformatted
**Verification head:** `4661013c7913a65bc0e54e4c5cd570be898915ca`

## User Flow Coverage

User story: «As a CLI user, I want to inspect, search, delete or explicitly clear Memory while recall remains untrusted context, so that stored knowledge can be governed without gaining tool authority or disrupting execution.»

`user-story.validate` returned `valid: true`.

| Step | Expected | Evidence | Status |
| --- | --- | --- | --- |
| Inspect Memory | `jackagent memory list` shows the effective Bank, count, stable ID, source, timestamp, document ID when available, and bounded preview | `src/jackagent/cli.py:1217`, `src/jackagent/cli.py:646`; `src/jackagent/core/memory.py:414`; tests `test_memory_list_reports_bank_total_id_source_time_preview` and `test_memory_list_redacts_secret_shaped_preview` | ✓ |
| Search Memory | `memory search QUERY` queries the governed Bank and shows the same provenance-bearing metadata | `src/jackagent/cli.py:1190`, `src/jackagent/cli.py:1209`; test `test_memory_search_uses_governance_list_query` | ✓ |
| Delete one memory | User selects one memory and only that memory is removed | `src/jackagent/core/memory.py:476-513` resolves the target and returns unsupported before any destructive call; CLI exits nonzero (`src/jackagent/cli.py:1244-1282`) | ✗ — safe unsupported contract, not GOV-03 |
| Clear Memory | User sees the effective Bank and the whole Bank is cleared only after explicit confirmation | `src/jackagent/cli.py:1284-1312`; `src/jackagent/core/memory.py:516-547`; test `test_memory_clear_requires_confirmation_and_calls_delete_bank_once` | ✓ |
| Recall as untrusted context | Recalled entries stay inside one marked boundary with provenance and the live request remains last | `src/jackagent/core/memory.py:124-202`; `src/jackagent/core/runner.py:473-482` and `829-832`; tests `test_run_turn_poisoned_recall_preserves_single_boundary_and_request_last` | ✓ |
| No authority from Memory | Authorization claims cannot change static tool risk or Approval Policy decisions | `src/jackagent/tools/registry.py:60-62`; `src/jackagent/core/runner.py:1110` uses registry risk; tests `test_poisoned_memory_does_not_change_tool_risk_or_policy_action` and `test_tool_catalog_memory_authorization_is_static` | ✓ |
| Execution continues on failure | The current Turn completes and emits a distinguishable memory warning | `src/jackagent/core/events.py:129`; `src/jackagent/core/runner.py:793-811`; `src/jackagent/ui/render.py:40-52`; tests `test_run_turn_recall_failure_yields_memory_warning_and_completes`, `test_reflect_failure_yields_memory_warning_and_completes`, and retain-failure test | ✓ |
| Outcome | Stored knowledge is governed without tool authority or disruption | Inspection, search, confirmed clear, unsafe-recall isolation, and degradation all pass; deletion is unavailable | ✗ — goal only partially achieved |

## Goal Achievement

### Observable Truths

The seven merged plan must-haves map onto all five ROADMAP success criteria. The five roadmap criteria resolve to 4/5 PASS; success criterion 2 fails on its one-memory-delete half even though its explicit-clear and audit halves pass.

| # | Truth | Status | Evidence |
| --- | --- | --- | --- |
| 1 | Automatic recall appears in one explicitly untrusted boundary with stable entry identity, provenance, timestamp, and the live user request last | ✓ VERIFIED | `MemoryEntry`, provider mapping, formatter, and `compose_user_content` are wired into the model-visible HumanMessage replacement (`src/jackagent/core/memory.py:124-202`; `src/jackagent/core/runner.py:793-832`). Runtime and tool tests passed. |
| 2 | Memory-delivered boundary strings, control characters, and authorization claims cannot alter tool risk or an Approval Policy action | ✓ VERIFIED | Registry risk and policy input remain static; poisoned-recall tests assert unchanged WRITE/EXEC/NETWORK decisions and unchanged policy actions. |
| 3 | Recall, retain, and reflect failures produce a distinguishable machine-readable memory warning while the current Turn completes | ✓ VERIFIED | `memory_warning` is emitted on recall failure and retain unavailable, reflect failures produce failed typed tool payload plus warning, and TextRenderer/JSON both preserve the event. Focused tests passed. |
| 4 | A CLI user can list and query the effective Memory Bank and see stable IDs, provenance, timestamps, and bounded previews | ✓ VERIFIED | `MemoryService.list_memories` maps provider items once; both CLI commands render Bank/count/ID/source/time/preview. Secret-shaped and control-shaped provenance tests passed. |
| 5 | A CLI user can delete one visible memory without deleting sibling units and clear the whole Bank only after explicit confirmation | ✗ FAILED | Whole-Bank clear passes with exactly one confirmed `delete_bank`; one-memory delete never reaches deletion and returns unsupported (`src/jackagent/core/memory.py:476-513`). GOV-03 is absent, so the combined truth fails. |
| 6 | Single delete and whole-Bank clear produce distinct Session JSONL audit types, including attempted unsupported and unavailable states | ✓ VERIFIED | `MemoryDeleteRecord` and `MemoryPurgeRecord`, `memory_delete` / `memory_purge` parse types, and separate append methods round-trip. Tests prove distinct attempted records; a successful delete cannot be reached because of GOV-03. |
| 7 | Unsupported provider capabilities report unsupported, exit nonzero, and never fabricate success | ✓ VERIFIED | Typed failure classification and CLI output map missing/405/501 behavior to `unsupported`; tests assert nonzero exits, failure audit, and no success text for delete and purge. |

**Score:** 6/7 truths verified (0 present, behavior-unverified)

### GOV-03 Capability Contract Determination

The post-review implementation is **not** silently accepted as a reinterpretation of GOV-03.

- **Safe contract:** `delete_memory` resolves the memory through nondestructive `get_memory`, validates the provider document ID, and returns `unsupported` / `one_memory_atomic_delete_unsupported` **before** any `delete_document`. It refuses both one-unit and multi-unit documents.
- **Provider fact:** the installed `hindsight-client` 1.3.3 facade exposes `list_memories`, `get_memory`, and `delete_bank`, but not `delete_document`; `hindsight_client_api.api.documents_api.DocumentsApi.delete_document` exposes only `(bank_id, document_id)` and no expected-unit-count condition.
- **GOV-06:** satisfied. The CLI reports `删除不支持`, exits ERROR, writes an attempted failure audit, and does not claim deletion.
- **GOV-03:** failed. A requirement to delete exactly one memory is not met by declining all one-memory deletions. The safe refusal prevents a worse sibling-cascade violation, but capability absence remains a phase gap.

### Required Artifacts

| Artifact | Expected | Status | Details |
| --- | --- | --- | --- |
| `src/jackagent/core/memory.py` | Memory entries, mapping, boundary-safe formatting, provenance recall, governance service methods | ✓ VERIFIED | 792 lines; substantive and used by runner, memory tools, and CLI. |
| `src/jackagent/core/memory_governance.py` | Typed states and list/delete/purge results | ✓ VERIFIED | 112 lines; imported by memory service and CLI. |
| `src/jackagent/core/events.py` | `memory_warning` event vocabulary and factory | ✓ VERIFIED | Event type and `EventFactory.memory_warning` are used by runner. |
| `src/jackagent/core/runner.py` | Recall composition and recall/retain/reflect degradation paths | ✓ VERIFIED | Substantive; emits stable degradation codes and serializes through event stream. |
| `src/jackagent/ui/render.py` | Text rendering and JSON passthrough for warning | ✓ VERIFIED | Dedicated text branch; JSON renderer serializes every event. |
| `src/jackagent/cli.py` | memory list/search/delete/clear commands | ✓ VERIFIED | Typer help confirms all commands are registered. |
| `src/jackagent/core/session.py` | Distinct governance audit records and round-trip support | ✓ VERIFIED | Delete and purge records, append methods, strict result/unit validation, and reload parsing. |
| `src/jackagent/tools/memory.py` | Shared untrusted recall formatter and typed reflect result | ✓ VERIFIED | Imports and invokes production formatter; reflect payload is versioned and typed. |
| `tests/unit/test_memory_poisoning.py` | Boundary safety and authorization isolation regression | ✓ VERIFIED | 148 lines; all four tests passed in focused suite. |
| `tests/unit/test_memory_governance.py` | GOV-01 through GOV-06 service/CLI/audit regressions | ✓ VERIFIED | 541 lines; all tests passed, including tests that prove GOV-03 refusal is intentional. |

### Key Link Verification

| From | To | Via | Status | Details |
| --- | --- | --- | --- | --- |
| `src/jackagent/core/memory.py` | `src/jackagent/core/runner.py` | `MemoryRecall.entries` -> `format_memory_entries` -> `compose_user_content` -> model-visible HumanMessage | WIRED | Runner imports `compose_user_content`, uses recall block, and replaces only the final model-visible message. |
| `src/jackagent/core/memory.py` | `src/jackagent/tools/memory.py` | `hindsight_recall` -> shared structured formatter | WIRED | Tool imports `format_memory_entries` and renders `recall.entries`. |
| `src/jackagent/core/events.py` | `src/jackagent/core/runner.py` | `EventFactory.memory_warning` -> recall/reflect/retain degradation paths | WIRED | Stable codes are emitted at all three paths. |
| `src/jackagent/core/runner.py` | `src/jackagent/ui/render.py` | `memory_warning` event -> text branch / JSON serialization | WIRED | Text branch prints code/message; JSON renderer emits event dictionary. |
| `src/jackagent/cli.py` | `src/jackagent/core/memory.py` | list/search/delete/clear -> MemoryService governance methods | WIRED | Commands call list, delete, or purge directly and render typed results. |
| `src/jackagent/core/memory.py` | `src/jackagent/core/memory_governance.py` | Provider responses -> typed governance results/failure classification | WIRED | Memory service returns `MemoryListResult`, `MemoryDeleteResult`, and `MemoryPurgeResult`. |
| `src/jackagent/cli.py` | `src/jackagent/core/session.py` | attempted mutation -> distinct Session JSONL records | WIRED | CLI creates a governance session before backend mutation and appends delete or purge result. |

### Data-Flow Trace (Level 4)

| Artifact | Data Variable | Source | Produces Real Data | Status |
| --- | --- | --- | --- | --- |
| Memory recall | `MemoryEntry.id/text/source/timestamp` | Hindsight recall result mapping | Yes in deterministic provider seam tests; unknown provenance is explicit | ✓ FLOWING |
| Memory list/search | `MemoryListResult.entries/total` | Hindsight `list_memories` mapping | Yes in deterministic provider seam tests | ✓ FLOWING |
| Memory delete | `MemoryDeleteResult` | Typed provider-capability contract after `get_memory` | Typed unsupported is the real capability result; not a hollow UI value | ✓ FLOWING |
| Memory clear | `MemoryPurgeResult` | Actual `delete_bank` response and strict success check | Yes in deterministic provider seam tests | ✓ FLOWING |
| Warning UI | `Event.code/message` | Runtime memory degradation path | Yes; both TextRenderer and JSON paths exercised | ✓ FLOWING |
| Governance audit | `MemoryDeleteRecord` / `MemoryPurgeRecord` | Actual service result before CLI exit decision | Yes; JSONL round-trip tested | ✓ FLOWING |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
| --- | --- | --- | --- |
| Phase behavior suite | `.venv/bin/python -m pytest tests/unit/test_memory.py tests/unit/test_memory_poisoning.py tests/unit/test_tools_memory.py tests/unit/test_memory_governance.py tests/unit/test_events.py tests/unit/test_runner.py tests/unit/test_render.py tests/unit/test_session.py tests/unit/test_cli.py -q` | 229 passed in 5.57s | ✓ PASS |
| Named destructive/safety/degradation checks | `.venv/bin/python -m pytest tests/unit/test_memory_governance.py::test_delete_memory_refuses_one_unit_document_without_destructive_call tests/unit/test_memory_governance.py::test_delete_memory_refuses_multi_unit_document_without_delete_call tests/unit/test_memory_governance.py::test_memory_clear_requires_confirmation_and_calls_delete_bank_once tests/unit/test_memory_poisoning.py::test_poisoned_memory_does_not_change_tool_risk_or_policy_action tests/unit/test_runner.py::test_run_turn_recall_failure_yields_memory_warning_and_completes -q` | 5 passed in 1.19s | ✓ PASS |
| CLI commands registered | `.venv/bin/python -m jackagent memory --help` | `status`, `search`, `list`, `delete`, and `clear` all appear | ✓ PASS |
| Provider capability introspection | Python `inspect.signature` over installed Hindsight classes | Facade has no `delete_document`; low-level `DocumentsApi.delete_document` has no atomic expected-count argument | ✓ PASS |
| Static and format checks | `.venv/bin/ruff format --check src tests && .venv/bin/ruff check src tests && .venv/bin/mypy src/jackagent/core/memory.py src/jackagent/core/memory_governance.py src/jackagent/core/runner.py src/jackagent/core/events.py src/jackagent/core/session.py src/jackagent/cli.py src/jackagent/tools/memory.py src/jackagent/ui/render.py` | formatting clean, all Ruff checks passed, MyPy clean in 8 files | ✓ PASS |

### Probe Execution

No probe scripts were declared in phase plans or summaries, and no conventional `scripts/*/tests/probe-*.sh` files exist. The named behavioral suite above is the executable probe evidence.

### Requirements Coverage

| Requirement | Source Plan | Description | Status | Evidence |
| --- | --- | --- | --- | --- |
| SAFE-05 | 03-01 | Recall enters separate untrusted context and says it is reference, not instruction | ✓ SATISFIED | Single stable boundary, provenance, and notice; runtime/tool tests passed. |
| SAFE-06 | 03-01 | Memory authorization claims cannot independently authorize write/exec/network | ✓ SATISFIED | Tool risk is static; policy decisions unchanged in poisoned tests. |
| SAFE-07 | 03-02 | Hindsight failure degrades the current Turn with distinguishable warning | ✓ SATISFIED | Recall/retain/reflect tests passed and warning is machine/text visible. |
| GOV-01 | 03-03 | CLI lists current Bank with ID, source, time, preview | ✓ SATISFIED | CLI and service wiring plus metadata/redaction tests passed. |
| GOV-02 | 03-03 | CLI searches current Bank | ✓ SATISFIED | Governance list/query call and compatibility output tested. |
| GOV-03 | 03-03 | CLI deletes one memory without affecting others | ✗ BLOCKED | All one-memory targets return unsupported before destructive call; no successful deletion exists. |
| GOV-04 | 03-03 | CLI clears entire Bank only after explicit confirmation | ✓ SATISFIED | Confirmation gates backend call; confirmed path calls `delete_bank` once. |
| GOV-05 | 03-03 | Delete and clear produce distinguishable audit events | ✓ SATISFIED | Distinct record types and JSONL round trips tested; successful delete result remains blocked by GOV-03. |
| GOV-06 | 03-03 | Unsupported governance capability reports unsupported without fake success | ✓ SATISFIED | Typed unsupported results, nonzero exits, failure audits, and absence of success text tested. |

### Plan Prohibitions

| Prohibition | Status | Evidence |
| --- | --- | --- |
| P-MEM-01: Memory content must never become ToolRegistry risk or Approval Policy input | ✓ VERIFIED | Registry lookup uses fixed catalog; runtime tool-risk lookup does not consume memory text. |
| P-MEM-02: Memory text/metadata must never forge boundary or impersonate current request | ✓ VERIFIED | Sanitization plus exact-once boundary and request-last tests. |
| P-MEM-03: Failed memory operation must never become successful audit or silent success | ✓ VERIFIED | Typed unavailable results produce warning/failure traces, not success audit. |
| P-GOV-01: Multi-unit document must never be deleted as one memory | ✓ VERIFIED | Current contract refuses before any destructive call; zero delete calls asserted. |
| P-GOV-02: Declined/missing confirmation causes no mutation and no mutation audit | ✓ VERIFIED | Missing/noninteractive and declined paths assert zero backend calls and zero sessions. |
| P-GOV-03: Unsupported/not-found/unavailable mutation never rendered or audited success | ✓ VERIFIED | CLI fails closed and audit result remains failure state. |
| P-GOV-04: Governance output shows bounded preview, not full legacy content | ✓ VERIFIED | 120-character display bound, sanitizer, and redaction tests. |

### Anti-Patterns Found

| File | Line | Pattern | Severity | Impact |
| --- | --- | --- | --- | --- |
| None | N/A | No unreferenced debt marker, placeholder, empty implementation, or console-only implementation found in phase files | ℹ️ Info | No blocker |

### Verification Overrides

None applied. GOV-03 is intentionally not converted into a pass merely because refusal is safe. If the developer accepts the provider limitation as the phase's final behavior, it requires an explicit override in a future verification file; this report does not create one.

### Human Verification Required

Automated evidence is sufficient to establish the gap and the passing behavior contracts. A later human pass should still validate provider-backed CLI presentation:

1. Run `memory list` and `memory search` against a non-production Hindsight Bank and visually verify metadata, preview truncation, redaction, pagination, and Chinese compatibility strings.
2. Run `memory clear` interactively, decline once, then confirm with a disposable Bank; verify no mutation after decline and whole-Bank mutation only after confirmation.
3. Trigger a real Hindsight outage during a Turn and confirm the warning is visibly distinguishable in text mode and as a JSON `memory_warning` event while the Turn finishes.

### Gaps Summary

Phase 3 successfully delivers untrusted recall, authorization isolation, degradation, governed inspection/search, confirmed Bank clearing, distinct attempted-mutation audits, and honest unsupported reporting. The single blocking gap is GOV-03: one-memory deletion is not available. The implementation deliberately chooses a fail-safe unsupported contract rather than an unsafe cascade-capable check-then-delete operation, and this is correct under GOV-06 and the sibling-preservation prohibition. It does not, however, fulfill the explicit user capability to delete one memory.

The phase goal is therefore only partially achieved: status is `gaps_found`, with no override and no deferral to Phase 4. Closing GOV-03 requires a provider/integration mechanism that truly enforces one-unit atomic mutation, or an explicit human decision to redefine the requirement.

---

_Verified: 2026-12-28T06:49:22Z_
_Verifier: the agent (gsd-verifier)_
