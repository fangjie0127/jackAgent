---
phase: "4"
slug: "memory-observability-behavioral-acceptance"
# status lifecycle: draft (seeded by plan-phase) → validated (set by validate-phase §6)
# audit-milestone §5.5 distinguishes NOT-VALIDATED (draft) from PARTIAL (validated + nyquist_compliant: false) (#2117)
status: draft
nyquist_compliant: false
wave_0_complete: false
created: "2026-12-28"
---

# Phase 4 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest 9.2.0 |
| **Config file** | `pyproject.toml` |
| **Quick run command** | `.venv/bin/python -m pytest tests/unit/test_memory_observability.py tests/unit/test_memory_behavior_acceptance.py -q` |
| **Full suite command** | `.venv/bin/python -m pytest tests -q` |
| **Estimated runtime** | ~10 seconds quick / ~60 seconds full |

---

## Sampling Rate

- **After every task commit:** Run the task's requirement-specific named tests plus `.venv/bin/ruff check` on the touched files.
- **After every plan wave:** Run the quick command plus `.venv/bin/ruff format --check src tests` and `.venv/bin/ruff check src tests`.
- **Before `/gsd-verify-work`:** Full pytest suite, ruff format, ruff check, and strict mypy must be green (full suite runs unsandboxed; baseline 1504 passed on 2026-12-28).
- **Max feedback latency:** 30 seconds quick / 60 seconds full.

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Threat Ref | Secure Behavior | Test Type | Automated Command | File Exists | Status |
|---------|------|------|-------------|------------|-----------------|-----------|-------------------|-------------|--------|
| 04-01-01 | 01 | 1 | OBS-02 | T-04-01, T-04-02 | Retention metrics audited with counts and outcome; old JSONL lines still load; no rejected content in audits | unit/CLI/audit | `.venv/bin/python -m pytest tests/unit/test_memory_observability.py -q` | ❌ W0 (created by this task) | ⬜ pending |
| 04-01-02 | 01 | 1 | OBS-03 | T-04-04, T-04-01 | Recall provenance availability audited; zero-hit recall is not degraded | unit/CLI/audit | `.venv/bin/python -m pytest tests/unit/test_memory_observability.py::test_recall_metrics_and_provenance_are_audited tests/unit/test_memory_observability.py::test_zero_hit_recall_is_not_degraded tests/unit/test_memory_observability.py::test_memory_recall_record_round_trips_old_and_new_lines -q` | ❌ W0 (created by this task) | ⬜ pending |
| 04-01-03 | 01 | 1 | OBS-02 | T-04-01, T-04-03 | Rejected/unavailable retention audited without content; model payload carries counts | unit/tool/audit | `.venv/bin/python -m pytest tests/unit/test_memory_observability.py tests/unit/test_memory.py tests/unit/test_tools_memory.py tests/unit/test_runner.py tests/unit/test_session.py tests/unit/test_cli.py -q` | ❌ W0 (created by this task) | ⬜ pending |
| 04-02-01 | 02 | 2 | OBS-01 | T-04-05, T-04-06 | diagnose() snapshot honest; no destructive probes; unsupported/unknown typed | unit/service | `.venv/bin/python -m pytest tests/unit/test_memory_observability.py -q && .venv/bin/ruff check src/jackagent/core/memory.py tests/unit/fakes.py && .venv/bin/mypy src/jackagent/core/memory.py tests/unit/fakes.py` | ❌ W0 (extended by this task) | ⬜ pending |
| 04-02-02 | 02 | 2 | OBS-01 | T-04-05, T-04-07, T-04-08 | Doctor shows five separate memory rows; legacy line preserved; degradation warn-only | CLI | `.venv/bin/python -m pytest tests/unit/test_memory_observability.py tests/unit/test_cli.py -q` | ❌ W0 (extended by this task) | ⬜ pending |
| 04-02-03 | 02 | 2 | OBS-04 | T-04-07 | --no-memory, status, search, doctor vocabulary pinned; --no-memory constructs no service | CLI/regression | `.venv/bin/python -m pytest tests/unit/test_memory_observability.py::test_memory_cli_surface_remains_backward_compatible tests/unit/test_memory_observability.py::test_no_memory_flag_skips_memory_service_construction tests/unit/test_memory_governance.py tests/unit/test_stable_memory_identity.py tests/unit/test_cli.py -q` | ❌ W0 (extended by this task) | ⬜ pending |
| 04-03-01 | 03 | 2 | VAL-01, VAL-02, VAL-03 | T-04-09, T-04-11 | Secrets never reach backend (auto + model); temporary discarded/durable retained; harness never contacts live services | CLI acceptance | `.venv/bin/python -m pytest tests/unit/test_memory_behavior_acceptance.py -q` | ❌ W0 (created by this task) | ⬜ pending |
| 04-03-02 | 03 | 2 | VAL-04 | T-04-12 | Identity matrix: explicit > identity > workspace; untrusted config cannot redirect | CLI acceptance | `.venv/bin/python -m pytest tests/unit/test_memory_behavior_acceptance.py::test_bank_identity_resolution_matrix -q` | ❌ W0 (created by this task) | ⬜ pending |
| 04-03-03 | 03 | 2 | VAL-05, VAL-06 | T-04-10 | Governance matrix with distinct audits; poisoned recall cannot change policy or bypass approval | CLI acceptance/security | `.venv/bin/python -m pytest tests/unit/test_memory_behavior_acceptance.py tests/unit/test_memory_poisoning.py tests/unit/test_memory_governance.py -q` | ❌ W0 (created by this task) | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

- [ ] `tests/unit/test_memory_observability.py` — created by 04-01 Task 1, extended by 04-01 Tasks 2-3 and all 04-02 tasks (OBS-01..OBS-04)
- [ ] `tests/unit/test_memory_behavior_acceptance.py` — created by 04-03 Task 1, extended by 04-03 Tasks 2-3 (VAL-01..VAL-06)
- [ ] `tests/unit/fakes.py` — extended only with `fail_list` injection by 04-02 Task 1 if absent

No new test framework or dependency is a Wave 0 gap; existing CliRunner + FakeHindsightClient + ScriptedChatModel fixtures cover all requirements.

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| *(none)* | | | |

All phase behaviors have automated verification.

---

## Validation Sign-Off

- [ ] All tasks have `<automated>` verify or Wave 0 dependencies
- [ ] Sampling continuity: no 3 consecutive tasks without automated verify
- [ ] Wave 0 covers all MISSING references
- [ ] No watch-mode flags
- [ ] Feedback latency < 60s
- [ ] `nyquist_compliant: true` set in frontmatter

**Approval:** pending
