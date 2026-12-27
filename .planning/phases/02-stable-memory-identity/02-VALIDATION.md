---
phase: "2"
slug: "stable-memory-identity"
status: validated
nyquist_compliant: true
wave_0_complete: true
created: "2026-12-27"
---

# Phase 2 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest 9.2.0 |
| **Config file** | `pyproject.toml` |
| **Quick run command** | `.venv/bin/python -m pytest tests/unit/test_stable_memory_identity.py tests/unit/test_cli_trust.py -q` |
| **Full suite command** | `.venv/bin/python -m pytest tests/unit/test_stable_memory_identity.py tests/unit/test_cli_trust.py -q && .venv/bin/ruff check src tests` |
| **Estimated runtime** | ~3 seconds |

---

## Sampling Rate

- **After every task commit:** Run the quick command plus `.venv/bin/ruff check src tests`.
- **After every plan wave:** Run the full phase command plus `.venv/bin/ruff format --check src tests`.
- **Before `$gsd-verify-work`:** The phase gate must be green.
- **Max feedback latency:** 5 seconds for the quick command.

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Threat Ref | Secure Behavior | Test Type | Automated Command | File Exists | Status |
|---------|------|------|-------------|------------|-----------------|-----------|-------------------|-------------|--------|
| 02-01-01 | 01 | 1 | IDENT-01 | T-02-01 | Explicit bank wins over identity and workspace | unit | `.venv/bin/python -m pytest tests/unit/test_stable_memory_identity.py::test_explicit_bank_beats_project_identity_and_workspace -q` | ✅ exists | ✅ green |
| 02-01-01 | 01 | 1 | IDENT-02 | T-02-02 | Identity resolves to the same bank across resolved paths and rebind | unit | `.venv/bin/python -m pytest tests/unit/test_stable_memory_identity.py::test_project_identity_bank_is_stable_across_resolved_paths_and_rebind -q` | ✅ exists | ✅ green |
| 02-01-01 | 01 | 1 | IDENT-03 | — | Blank/absent identity preserves workspace derivation | unit | `.venv/bin/python -m pytest tests/unit/test_stable_memory_identity.py::test_missing_or_blank_identity_preserves_workspace_bank -q` | ✅ exists | ✅ green |
| 02-01-01 | 01 | 1 | Identity schema | T-02-04 | Identity is project-only, bounded, and whitespace-safe | unit + config | `.venv/bin/python -m pytest tests/unit/test_stable_memory_identity.py::test_project_identity_schema_is_project_only_and_fail_closed -q` | ✅ exists | ✅ green |
| 02-01-01 | 01 | 1 | IDENT-04 | T-02-01 | Untrusted config cannot populate project identity or an attacker bank | unit + config | `.venv/bin/python -m pytest tests/unit/test_stable_memory_identity.py::test_untrusted_identity_config_does_not_populate_memory_config -q` | ✅ exists | ✅ green |
| 02-01-01 | 01 | 1 | OBS-04 subset + resolver parity | T-02-05 | Runtime, `memory status`, and MCP URL substitution use the same bank | unit + CLI | `.venv/bin/python -m pytest tests/unit/test_stable_memory_identity.py::test_memory_status_reports_bank_source tests/unit/test_stable_memory_identity.py::test_mcp_url_substitutes_identity_bank -q` | ✅ exists | ✅ green |
| 02-01-02 | 01 | 1 | IDENT-02 | T-02-02 | Moved/cloned checkout reconfirms at the new path before identity activates | CLI + trust | `.venv/bin/python -m pytest tests/unit/test_cli_trust.py::test_moved_or_cloned_identity_config_requires_path_reconfirmation -q` | ✅ extend | ✅ green |
| 02-01-02 | 01 | 1 | IDENT-04 | T-02-01/T-02-02 | Untrusted attacker bank and identity fall back to workspace and persist no trust | CLI + trust | `.venv/bin/python -m pytest tests/unit/test_cli_trust.py::test_untrusted_identity_config_falls_back_to_workspace_bank -q` | ✅ extend | ✅ green |
| 02-01-02 | 01 | 1 | IDENT-04 | T-02-01 | Changed trusted config falls back until exact-bytes reconfirmation | CLI + trust | `.venv/bin/python -m pytest tests/unit/test_cli_trust.py::test_changed_identity_config_falls_back_until_reconfirmed -q` | ✅ extend | ✅ green |
| 02-01-02 | 01 | 1 | Trust visibility | — | `config trust` discloses the project-identity ownership consequence | CLI + trust | `.venv/bin/python -m pytest tests/unit/test_cli_trust.py::test_config_trust_discloses_identity_consequence -q` | ✅ extend | ✅ green |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

- [x] `tests/unit/test_stable_memory_identity.py::test_explicit_bank_beats_project_identity_and_workspace` — IDENT-01 — created by Task 1
- [x] `tests/unit/test_stable_memory_identity.py::test_project_identity_bank_is_stable_across_resolved_paths_and_rebind` — IDENT-02 — created by Task 1
- [x] `tests/unit/test_stable_memory_identity.py::test_missing_or_blank_identity_preserves_workspace_bank` — IDENT-03 — created by Task 1
- [x] `tests/unit/test_stable_memory_identity.py::test_project_identity_schema_is_project_only_and_fail_closed` — isolation and fail-closed schema — created by Task 1
- [x] `tests/unit/test_stable_memory_identity.py::test_untrusted_identity_config_does_not_populate_memory_config` — config trust boundary — created by Task 1
- [x] `tests/unit/test_stable_memory_identity.py::test_memory_status_reports_bank_source` — observable source — created by Task 1
- [x] `tests/unit/test_stable_memory_identity.py::test_mcp_url_substitutes_identity_bank` — resolver parity — created by Task 1
- [x] `tests/unit/test_cli_trust.py::test_moved_or_cloned_identity_config_requires_path_reconfirmation` — IDENT-02 lifecycle — extended by Task 2
- [x] `tests/unit/test_cli_trust.py::test_untrusted_identity_config_falls_back_to_workspace_bank` — IDENT-04 — extended by Task 2
- [x] `tests/unit/test_cli_trust.py::test_changed_identity_config_falls_back_until_reconfirmed` — changed trust lifecycle — extended by Task 2
- [x] `tests/unit/test_cli_trust.py::test_config_trust_discloses_identity_consequence` — trust visibility — extended by Task 2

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
- [x] Feedback latency < 5s
- [x] `nyquist_compliant: true` set in frontmatter

**Approval:** verified 2026-12-27


## Validation Audit

| Audit Date | Gaps Found | Resolved | Escalated | Run By |
|------------|------------|----------|-----------|--------|
| 2026-12-27 | 0 | 0 | 0 | GSD validate-phase |
