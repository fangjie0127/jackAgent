---
phase: "2"
slug: "stable-memory-identity"
status: draft
nyquist_compliant: false
wave_0_complete: false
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
| **Quick run command** | `.venv/bin/python -m pytest tests/unit/test_memory.py tests/unit/test_config.py tests/unit/test_cli_trust.py -q` |
| **Full suite command** | `.venv/bin/python -m pytest tests/unit/test_memory.py tests/unit/test_config.py tests/unit/test_cli_trust.py -q && .venv/bin/ruff check src tests` |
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
| 02-01-01 | 01 | 1 | IDENT-01 | T-02-01 | Explicit bank wins over identity and workspace | unit | `.venv/bin/python -m pytest tests/unit/test_memory.py -k resolve_bank -q` | ✅ extend | ⬜ pending |
| 02-01-02 | 01 | 1 | IDENT-02 | T-02-02 | Identity resolves to the same bank across trusted paths | unit + config | `.venv/bin/python -m pytest tests/unit/test_config.py tests/unit/test_cli_trust.py -q` | ✅ extend | ⬜ pending |
| 02-01-03 | 01 | 1 | IDENT-03 | — | Blank/absent identity preserves workspace derivation | unit | `.venv/bin/python -m pytest tests/unit/test_memory.py -k resolve_bank -q` | ✅ extend | ⬜ pending |
| 02-01-04 | 01 | 1 | IDENT-04 | T-02-03 | Untrusted or changed identity config cannot redirect the bank | CLI + config | `.venv/bin/python -m pytest tests/unit/test_cli_trust.py -q` | ✅ extend | ⬜ pending |
| 02-01-05 | 01 | 1 | Identity schema | T-02-04 | Identity is project-only, bounded, and whitespace-safe | unit | `.venv/bin/python -m pytest tests/unit/test_config.py -k project_identity -q` | ❌ W0 | ⬜ pending |
| 02-01-06 | 01 | 1 | OBS-04 subset | — | `memory status` exposes effective bank source | CLI | `.venv/bin/python -m pytest tests/unit/test_cli.py::test_memory_status_reports_bank_source -q` | ❌ W0 | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

- [ ] `tests/unit/test_memory.py::test_identity_bank_is_stable_across_workspaces` — IDENT-02
- [ ] `tests/unit/test_memory.py::test_explicit_bank_beats_project_identity` — IDENT-01
- [ ] `tests/unit/test_config.py::test_project_identity_is_project_only` — isolation guard
- [ ] `tests/unit/test_config.py::test_invalid_project_identity_raises` — malformed trusted config fails closed
- [ ] `tests/unit/test_cli_trust.py::test_untrusted_identity_config_falls_back_to_workspace_bank` — IDENT-04
- [ ] `tests/unit/test_cli.py::test_memory_status_reports_bank_source` — observable fallback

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
- [ ] Feedback latency < 5s
- [ ] `nyquist_compliant: true` set in frontmatter

**Approval:** pending
