---
phase: 01-durable-retention-write-safety
plan: 01
subsystem: memory
tags: [memory, retention, redaction, provenance, hindsight, safety]
requires: [RET-01, RET-02, RET-03, RET-04, RET-05, SAFE-01, SAFE-02, SAFE-03, SAFE-04]
provides:
  - durable automatic retention pipeline (src/jackagent/core/memory_retention.py)
  - MemoryConfig retention_mode / max_retain_chars / max_fact_chars
  - MemoryRetainOutcome accepted/rejected/unavailable states
  - hindsight_retain typed rejection payloads
affects:
  - src/jackagent/core/runner.py (_retain_turn trace outcomes)
  - src/jackagent/tools/memory.py (tool response contract)
tech-stack:
  added: []
  patterns:
    - shared retention decision module between automatic and model-triggered writes
    - deterministic marker-based candidate filtering with explicit remember-request priority
key-files:
  created:
    - src/jackagent/core/memory_retention.py
  modified:
    - src/jackagent/config.py
    - src/jackagent/core/memory.py
    - src/jackagent/core/runner.py
    - src/jackagent/tools/memory.py
    - tests/unit/test_cli.py
    - tests/unit/test_memory.py
    - tests/unit/test_runner.py
    - tests/unit/test_trace_runtime.py
    - tests/unit/test_tools_memory.py
decisions:
  - Automatic retention sends one Hindsight retain call per extracted atomic fact; provenance is normalized to source:chat / source:user / source:raw_debug.
  - Redaction runs before credential-label rejection; credential-labelled content is rejected (reason=credential) on every retain path, including raw debug.
  - Model-triggered retention skips long-term-value heuristics (the model already judged durability) but shares redaction, credential rejection, and length limits.
  - retain_ai=true resolves to retention_mode=raw_debug; combining it with explicitly selected durable mode is a config validation error.
metrics:
  duration: 45m
  completed: 2026-12-27
status: complete
actuals:
  tokens: 4900
  tasks: 2
  commits: 2
plan_head_before: 634353890db63178c0fef9f622bd43875ca64afa
plan_head_after: 3ad8246
---

# Quick 261227-juk: Spec Memory Quality & Lifecycle — Phase 1 Summary

Durable, sanitized retention pipeline: automatic turns now store redacted atomic facts only, explicit remember requests keep user provenance, raw retention requires explicit debug config, and model-triggered `hindsight_retain` shares the same safety gate.

## Task / Commit Table

| Task | Name | Commit | Files |
| ---- | ---- | ------ | ----- |
| 1 | Wire durable automatic retention end to end | 87deafc | src/jackagent/config.py, src/jackagent/core/memory_retention.py (new), src/jackagent/core/memory.py, src/jackagent/core/runner.py, tests/unit/test_cli.py, tests/unit/test_memory.py, tests/unit/test_runner.py, tests/unit/test_trace_runtime.py |
| 2 | Route model-triggered retention through the shared safety gate | 3ad8246 | src/jackagent/tools/memory.py, tests/unit/test_tools_memory.py |

Measured: `git rev-list --count 6343538..HEAD` = 2; `plan_head_after` = 3ad8246.

## Verification Evidence

| Check | Command | Result |
| ----- | ------- | ------ |
| 1 | `.venv/bin/python -m pytest tests/unit/test_cli.py tests/unit/test_memory.py -q` | 126 passed (required ≥111) |
| 2 | `.venv/bin/python -m pytest tests/unit/test_tools_memory.py tests/unit/test_registry.py tests/unit/test_approval_flow.py -q` | 45 passed (required ≥42) |
| 3 | `.venv/bin/ruff format --check src tests` | clean (100 files) |
| 4 | `.venv/bin/ruff check src tests` | clean |
| 5 | `.venv/bin/mypy --strict` on all 9 changed modules | clean |

Additional suites kept green: `test_runner.py` + `test_trace_runtime.py` (166 passed). TDD tracer gate: Task 1 verify re-run end to end after expansion — passed (`human_verify_mode = end-of-phase`, automated-only verify → no checkpoint required).

Behavior proven at the CLI boundary (FakeHindsightClient):

- Mixed durable/temporary turn stores exactly one redacted atomic fact (`用户偏好使用 uv 管理依赖`); assistant reply, `/tmp` path, and code fence never reach the backend.
- Temporary-only turn completes with zero retain calls.
- `记住：…` request stores the fact with `source:user` provenance and no secret-shaped value.
- `retention_mode = "raw_debug"` and legacy `retain_ai = true` both store the complete redacted user+assistant turn with `source:raw_debug`; `retain_ai = true` + explicit `retention_mode = "durable"` is rejected at config load.
- Approved `hindsight_retain` writes once with canonical `source:model`; caller `source:`/`workspace:` tags are dropped, other tags kept.
- Oversized content → `{"ok": false, "error": "content_rejected", "reason": "too_long"}`, zero backend calls; credential-labelled content → `reason: "credential"`, zero backend calls; Hindsight down → `{"ok": false, "error": "长期记忆服务不可用"}` with warning, distinct from rejection.
- `hindsight_retain` remains a write-risk catalog entry with unchanged Approval Policy behavior (registry + approval suites green).

## Deviations from Plan

**[Rule 3 - Blocking] Updated `tests/unit/test_runner.py` and `tests/unit/test_trace_runtime.py`**
- **Found during:** Task 1
- **Issue:** The planned `retain_turn` contract change (new `MemoryRetainOutcome` return state) and durable-fact pipeline changed retained content and rejection behavior, breaking 5 tests in suites not listed in the plan's task files but required for a green suite.
- **Fix:** Switched their fixtures to durable inputs / outcome-state assertions; committed with Task 1 (87deafc).
- **Files modified:** tests/unit/test_runner.py, tests/unit/test_trace_runtime.py

**[Rule 3 - Blocking] Removed dead `build_retain_content` / `MemoryRetain`**
- **Found during:** Task 1
- **Issue:** Plan replaces `build_retain_content` usage with the pipeline; the old helper and `MemoryRetain` dataclass became dead code (ruff/mypy would not flag them, but they contradict the single-path requirement).
- **Fix:** Deleted both; replaced by `MemoryRetainOutcome` and pipeline provenance tags.
- **Files modified:** src/jackagent/core/memory.py

Auth gates: none. No auth, package install, or human-action gates occurred.

## Deferred Scope

Implemented: complete Phase 1 vertical slice (RET-01…RET-05, SAFE-01…SAFE-04). Deferred to the already-defined roadmap sequence (per plan `deferred_scope`, unchanged):

| Roadmap phase | Deferred requirements | Reason |
| ------------- | --------------------- | ------ |
| Phase 2 — Stable Memory Identity | IDENT-01…IDENT-04 | Trusted-project configuration and fallback tests. |
| Phase 3 — Safe Recall & Governance | SAFE-05…SAFE-07, GOV-01…GOV-06 | Recall hardening and list/delete/purge governance need new Hindsight capability and CLI surfaces. |
| Phase 4 — Observability & Acceptance | OBS-01…OBS-04, VAL-01, VAL-04…VAL-06 | Doctor/audit expansion, governance acceptance, poisoning defenses. |

## Known Out-of-Scope Failures (pre-existing, not caused by this work)

These fail in the sandboxed executor environment and were verified unrelated to this change (environmental `PermissionError` on socket bind / missing external tooling); left untouched per scope boundary:

| Suite | Test | Cause |
| ----- | ---- | ----- |
| tests/unit/test_web_tools.py | 10 errors | sandbox denies network/socket operations |
| tests/unit/test_mcp_manager.py | `test_url_template_and_header_env_expansion`, streamable-http transport | sandbox `PermissionError` on socketserver bind |
| tests/unit/test_office_e2e.py | 2 e2e tests | external officecli tooling assertion |

Known stubs: none. Threat surface: all plan threat-model mitigations (T-261227-juk-01/02/03) implemented on both write paths; no new surface outside the plan's threat model.
