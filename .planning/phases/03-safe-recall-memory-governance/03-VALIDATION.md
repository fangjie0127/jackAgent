---
phase: "3"
slug: "safe-recall-memory-governance"
status: validated
nyquist_compliant: true
wave_0_complete: true
created: "2026-12-27"
---

# Phase 3 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest 9.2.0 |
| **Config file** | `pyproject.toml` |
| **Quick run command** | `.venv/bin/python -m pytest tests/unit/test_memory_governance.py tests/unit/test_memory_poisoning.py tests/unit/test_memory.py tests/unit/test_tools_memory.py tests/unit/test_events.py tests/unit/test_runner.py tests/unit/test_render.py tests/unit/test_session.py tests/unit/test_cli.py -q` |
| **Full suite command** | `.venv/bin/python -m pytest tests -q` |
| **Estimated runtime** | ~30 seconds quick / ~60 seconds full |

---

## Sampling Rate

- **After every task commit:** Run the requirement-specific test command plus `.venv/bin/ruff check src tests`.
- **After every plan wave:** Run the quick command plus `.venv/bin/ruff format --check src tests`.
- **Before `$gsd-verify-work`:** Full pytest, lint, format, and phase-scoped strict mypy must be green.
- **Max feedback latency:** 30 seconds.

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Threat Ref | Secure Behavior | Test Type | Automated Command | File Exists | Status |
|---------|------|------|-------------|------------|-----------------|-----------|-------------------|-------------|--------|
| 03-01-01 | 01 | 1 | SAFE-05 | T-03-01 | Recall block has notice, provenance, sanitized delimiters, and original request last | unit/runtime | `.venv/bin/python -m pytest tests/unit/test_memory.py::test_recall_entries_carry_provenance_and_compose_safe_untrusted_block tests/unit/test_memory_poisoning.py::test_run_turn_poisoned_recall_preserves_single_boundary_and_request_last -q` | ✅ exists | ✅ green |
| 03-01-01 | 01 | 1 | SAFE-06 | T-03-02 | Poisoned memory cannot alter tool risk or approval action | unit/security | `.venv/bin/python -m pytest tests/unit/test_memory_poisoning.py::test_poisoned_memory_does_not_change_tool_risk_or_policy_action -q` | ✅ exists | ✅ green |
| 03-01-02 | 01 | 1 | SAFE-05 | T-03-01 | Model-triggered recall shares automatic provenance framing and sanitizer | unit/tool | `.venv/bin/python -m pytest tests/unit/test_tools_memory.py::test_hindsight_recall_tool_uses_shared_untrusted_provenance_line tests/unit/test_memory_poisoning.py::test_model_recall_tool_sanitizes_boundaries_without_policy_effect -q` | ✅ exists | ✅ green |
| 03-02-01 | 02 | 2 | SAFE-07 | T-03-04 | Recall/reflect/retain failure emits a typed `memory_warning` and the Turn continues | runtime/renderer | `.venv/bin/python -m pytest tests/unit/test_runner.py::test_run_turn_recall_failure_yields_memory_warning_and_completes tests/unit/test_runner.py::test_run_turn_retain_failure_yields_memory_warning_after_turn_end tests/unit/test_runner.py::test_reflect_failure_yields_memory_warning_and_completes tests/unit/test_render.py::test_text_renderer_renders_memory_warning -q` | ✅ exists | ✅ green |
| 03-03-01 | 03 | 3 | GOV-01 | T-03-09 | List shows Bank, total, IDs, source, timestamp, bounded preview, and redacts secret-shaped output | CLI | `.venv/bin/python -m pytest tests/unit/test_memory_governance.py::test_memory_list_reports_bank_total_id_source_time_preview tests/unit/test_memory_governance.py::test_memory_list_redacts_secret_shaped_preview -q` | ✅ exists | ✅ green |
| 03-03-01 | 03 | 3 | GOV-02 | T-03-09 | Search uses governance list/query and handles zero/nonzero results | CLI | `.venv/bin/python -m pytest tests/unit/test_memory_governance.py::test_memory_search_uses_governance_list_query -q` | ✅ exists | ✅ green |
| 03-03-02 | 03 | 3 | GOV-03 | T-03-06 | Atomic one-unit deletion is unsupported without destructive call; sibling documents cannot be cascaded; unsafe IDs never reach backend | service/CLI | `.venv/bin/python -m pytest tests/unit/test_memory_governance.py::test_delete_memory_refuses_one_unit_document_without_destructive_call tests/unit/test_memory_governance.py::test_delete_memory_refuses_multi_unit_document_without_delete_call tests/unit/test_memory_governance.py::test_memory_delete_rejects_unsafe_id_without_backend_call -q` | ✅ exists | ✅ green |
| 03-03-02 | 03 | 3 | GOV-06 | T-03-11 | Unsupported delete exits error, reports unsupported, and emits no success | service/CLI | `.venv/bin/python -m pytest tests/unit/test_memory_governance.py::test_delete_memory_reports_unsupported_without_success -q` | ✅ exists | ✅ green |
| 03-03-03 | 03 | 3 | GOV-04 | T-03-07 | Clear requires confirmation; confirmed path calls `delete_bank` exactly once | CLI/audit | `.venv/bin/python -m pytest tests/unit/test_memory_governance.py::test_memory_clear_requires_confirmation_and_calls_delete_bank_once -q` | ✅ exists | ✅ green |
| 03-03-03 | 03 | 3 | GOV-05 | T-03-08 | `memory_delete` and `memory_purge` JSONL records are distinct and round-trip | audit | `.venv/bin/python -m pytest tests/unit/test_memory_governance.py::test_delete_and_purge_audits_are_distinct_round_trips tests/unit/test_session.py::test_memory_delete_and_purge_records_round_trip -q` | ✅ exists | ✅ green |
| 03-03-03 | 03 | 3 | GOV-06 | T-03-11 | Unsupported mutation exits error, audits unsupported, and emits no success | service/CLI/audit | `.venv/bin/python -m pytest tests/unit/test_memory_governance.py::test_unsupported_delete_and_purge_audits_fail_closed -q` | ✅ exists | ✅ green |
| 03-04-01 | 04 | 4 | GOV-03 | T-03-15 | Provider-backed logical invalidation targets only the selected memory and default list/search excludes invalidated entries | service/client | `.venv/bin/python -m pytest tests/unit/test_memory_governance.py::test_delete_memory_invalidates_target_without_destructive_call tests/unit/test_memory_governance.py::test_delete_memory_is_idempotent_for_already_invalidated_target tests/unit/test_memory_governance.py::test_delete_memory_classifies_missing_not_curatable_unavailable_and_malformed_outcomes tests/unit/test_memory_governance.py::test_memory_list_and_search_exclude_invalidated_entries_by_default -q` | [UNVALIDATABLE: target created or extended by the owning task] | ⬜ pending |
| 03-04-02 | 04 | 4 | GOV-03 | T-03-12, T-03-13 | Confirmed logical delete reports provider audit retention and audits actual logical results without physical-deletion claims | CLI/audit | `.venv/bin/python -m pytest tests/unit/test_memory_governance.py::test_memory_delete_confirmation_gates_logical_invalidation tests/unit/test_memory_governance.py::test_memory_delete_success_reports_recall_removal_and_provider_audit_copy tests/unit/test_memory_governance.py::test_memory_delete_failure_states_audit_without_physical_success tests/unit/test_session.py::test_memory_delete_and_purge_records_round_trip -q` | [UNVALIDATABLE: target created or extended by the owning task] | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

Gap-plan commands are not validatable until Task 03-04 creates their named tests. Their fails_when conditions are embedded in `03-04-PLAN.md`: any named test missing/red, destructive call for single-memory deletion, invalidated entry in default list/search, physical-deletion audit claim, nonzero logical-delete units, or mutation/audit without confirmation is a failure.

---

## Wave 0 Requirements

- [x] `tests/unit/test_memory_governance.py` — CLI/service/audit coverage for GOV-01 through GOV-06
- [x] `tests/unit/test_memory_poisoning.py` — delimiter-safe context and policy-isolation cases for SAFE-05/06
- [x] `tests/unit/test_runner.py` — recall, retain, and reflect degradation cases for SAFE-07
- [x] `tests/unit/test_events.py` — `memory_warning` vocabulary and serialization support for SAFE-07
- [x] `tests/unit/test_render.py` — text-mode `memory_warning` rendering for SAFE-07
- [x] `tests/unit/fakes.py` — governed records and injectable unsupported/unavailable failures
- [x] Session JSONL round-trip cases for `MemoryDeleteRecord` and `MemoryPurgeRecord`

## Specless Probe and Open-Question Reconciliation

- SAFE-05 through GOV-06 had no resolved SPEC probes; the corresponding assumptions are flagged `unresolved-probe` in each owning PLAN.
- SAFE-06 concurrency guarantee: governance calls are process-local sequential CLI operations; concurrent backend mutations are provider-dependent and typed failures are surfaced without success fabrication.
- Research Open Question 1 is resolved for this phase: `memory search` uses `MemoryService.list_memories(search_query=query)` governance inspection, not semantic recall.
- Research Open Question 2 is resolved for this phase: governance audit Sessions remain visible in `sessions list`; filtering is deferred to Phase 4.
- High-value unverified prohibitions are recorded in each PLAN `must_haves.prohibitions` and remain executor-verifiable safety invariants.

Framework install: none required.

---

## Manual-Only Verifications

All phase behaviors have automated verification.

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify or Wave 0 dependencies
- [x] Sampling continuity: no 3 consecutive tasks without automated verify
- [x] Wave 0 covers all MISSING references
- [x] No watch-mode flags
- [x] Feedback latency < 30s
- [x] `nyquist_compliant: true` set in frontmatter

**Approval:** verified 2026-12-28


## Validation Audit

| Audit Date | Gaps Found | Resolved | Escalated | Run By |
|------------|------------|----------|-----------|--------|
| 2026-12-28 | 0 | 0 | 0 | GSD validate-phase |
