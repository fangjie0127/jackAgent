---
phase: "3"
slug: "safe-recall-memory-governance"
status: draft
nyquist_compliant: false
wave_0_complete: false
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
| **Quick run command** | `.venv/bin/python -m pytest tests/unit/test_memory_governance.py tests/unit/test_memory_poisoning.py tests/unit/test_memory.py tests/unit/test_tools_memory.py tests/unit/test_runner.py tests/unit/test_session.py tests/unit/test_cli.py -q` |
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
| 03-01-01 | 01 | 1 | SAFE-05 | T-03-06 | Recall block has notice, provenance, sanitized delimiters, and original request last | unit/runtime | `.venv/bin/python -m pytest tests/unit/test_memory_poisoning.py tests/unit/test_runner.py -q` | ❌ W0 | ⬜ pending |
| 03-01-01 | 01 | 1 | SAFE-06 | T-03-05 | Poisoned memory cannot alter tool risk or approval action | unit/security | `.venv/bin/python -m pytest tests/unit/test_memory_poisoning.py tests/unit/test_policy.py -q` | ❌ W0 | ⬜ pending |
| 03-01-01 | 01 | 1 | SAFE-07 | T-03-07 | Recall/retain failure emits `memory_warning` and the Turn continues | runtime/CLI | `.venv/bin/python -m pytest tests/unit/test_runner.py tests/unit/test_cli.py -q` | ✅ extend | ⬜ pending |
| 03-01-02 | 01 | 1 | GOV-01 | — | List shows Bank, total, IDs, source, timestamp, and preview | CLI | `.venv/bin/python -m pytest tests/unit/test_memory_governance.py::test_memory_list -q` | ❌ W0 | ⬜ pending |
| 03-01-02 | 01 | 1 | GOV-02 | — | Search uses governance list/query and handles zero/nonzero results | CLI | `.venv/bin/python -m pytest tests/unit/test_memory_governance.py::test_memory_search -q` | ❌ W0 | ⬜ pending |
| 03-01-02 | 01 | 1 | GOV-03 | T-03-03 | One-unit delete succeeds; sibling document returns unsupported without backend delete | service/CLI | `.venv/bin/python -m pytest tests/unit/test_memory_governance.py::test_memory_delete -q` | ❌ W0 | ⬜ pending |
| 03-01-02 | 01 | 1 | GOV-04 | T-03-04 | Clear requires confirmation; confirmed path calls `delete_bank` exactly once | CLI | `.venv/bin/python -m pytest tests/unit/test_memory_governance.py::test_memory_clear -q` | ❌ W0 | ⬜ pending |
| 03-01-02 | 01 | 1 | GOV-05 | T-03-08 | `memory_delete` and `memory_purge` JSONL records are distinct and round-trip | audit | `.venv/bin/python -m pytest tests/unit/test_session.py tests/unit/test_memory_governance.py -q` | ✅ extend | ⬜ pending |
| 03-01-02 | 01 | 1 | GOV-06 | T-03-03 | Unsupported operation exits error, audits unsupported, and emits no success | service/CLI | `.venv/bin/python -m pytest tests/unit/test_memory_governance.py::test_unsupported -q` | ❌ W0 | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

- [ ] `tests/unit/test_memory_governance.py` — CLI/service/audit coverage for GOV-01 through GOV-06
- [ ] `tests/unit/test_memory_poisoning.py` — delimiter-safe context and policy-isolation cases for SAFE-05/06
- [ ] `tests/unit/fakes.py` — governed records and injectable unsupported/unavailable failures
- [ ] Session JSONL round-trip cases for `MemoryDeleteRecord` and `MemoryPurgeRecord`

Framework install: none required.

---

## Manual-Only Verifications

All phase behaviors have automated verification.

---

## Validation Sign-Off

- [ ] All tasks have `<automated>` verify or Wave 0 dependencies
- [ ] Sampling continuity: no 3 consecutive tasks without automated verify
- [ ] Wave 0 covers all MISSING references
- [ ] No watch-mode flags
- [ ] Feedback latency < 30s
- [ ] `nyquist_compliant: true` set in frontmatter

**Approval:** pending
