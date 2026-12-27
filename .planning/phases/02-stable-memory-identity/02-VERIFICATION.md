---
phase: 02-stable-memory-identity
verified: 2026-12-27T12:18:23Z
status: passed
score: 6/6 must-haves verified
covered_files:
  - .planning/phases/02-stable-memory-identity/02-01-PLAN.md
  - .planning/phases/02-stable-memory-identity/02-01-SUMMARY.md
  - src/jackagent/cli.py
  - src/jackagent/config.py
  - src/jackagent/core/memory.py
  - src/jackagent/mcp/manager.py
  - src/jackagent/security/trust.py
  - tests/unit/test_cli_trust.py
  - tests/unit/test_stable_memory_identity.py
covered_digest: "v4:sha256:b33b259192e8aee0ec19fed61e25d93f72a44e462b23401639f2eddf23de0e3c"
behavior_unverified: 0
overrides_applied: 0
---

# Phase 2: Stable Memory Identity Verification Report

**Phase Goal:** Memory Bank ownership remains stable and safe across explicit configuration, project movement or cloning, and Workspace-only fallback.
**Verified:** 2026-12-27T12:18:23Z
**Status:** passed
**Re-verification:** No — initial verification

> **MVP mode format note:** ROADMAP sets `Mode: mvp`, but the phase goal is not in
> User Story format (`user-story.validate` → `false`). Per the explicit verification
> instruction, this report applies the standard goal-backward contract and verifies
> the four ROADMAP Success Criteria directly. All four are deterministic,
> CLI/test-bound behaviors with passing automated evidence; no user-flow UAT items
> are outstanding.

## Goal Achievement

### Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | A nonblank `memory.bank` other than `auto` wins over Project Identity and Workspace derivation (SC1 / IDENT-01) | ✓ VERIFIED | `resolve_bank_with_source` checks explicit first (`src/jackagent/core/memory.py:56-58`); `test_explicit_bank_beats_project_identity_and_workspace` asserts `team-bank`/`explicit` wins over identity and workspace in resolver + service; CLI explicit case in `test_memory_status_reports_bank_source` prints `显式配置` |
| 2 | A trusted `memory.project_identity` produces the same identity-derived Bank at different resolved workspace paths, after service rebind, and after move/clone with per-path trust reconfirmation (SC2 / IDENT-02) | ✓ VERIFIED | `test_project_identity_bank_is_stable_across_resolved_paths_and_rebind` proves path independence + rebind transition; `test_moved_or_cloned_identity_config_requires_path_reconfirmation` proves a clone falls back to Workspace until `remember_project_trust(clone_project)` at the new resolved path, then resolves to the same identity Bank |
| 3 | With no Project Identity, the exact existing Workspace hash Bank remains deterministic (SC3 / IDENT-03) | ✓ VERIFIED | `test_missing_or_blank_identity_preserves_workspace_bank` covers `MemoryConfig()`, `project_identity=None`, blank bank, and schema-rejected blank identity; `git show d43969b` confirms legacy `resolve_bank` was untouched (additive only), so golden-master parity is legitimate |
| 4 | Untrusted or changed project configuration cannot populate Project Identity or redirect the Bank; safe fallback and trust disclosure are observable (SC4 / IDENT-04) | ✓ VERIFIED | `test_untrusted_identity_config_does_not_populate_memory_config`, `test_untrusted_identity_config_falls_back_to_workspace_bank` (attacker bank + identity absent, no trust record persisted), `test_changed_identity_config_falls_back_until_reconfirmed`, `test_config_trust_discloses_identity_consequence` |
| 5 | Runtime `MemoryService`, `memory status`, and MCP `{bank_id}` substitution use the same source-aware Bank resolution result | ✓ VERIFIED | Single resolver: `MemoryService.__init__`/`rebind` via `resolve_bank_with_source` (`memory.py:157,173`); `cli.py:40,991-1000`; `mcp/manager.py:23,274`; `test_memory_status_reports_bank_source` + `test_mcp_url_substitutes_identity_bank` assert identical Bank IDs across all three consumers |
| 6 | Post-review hardening: untrusted Project Identity cannot inject terminal control sequences into the trust prompt (CR-01 fix) | ✓ VERIFIED | `str.isprintable()` rejection in `_validate_project_identity` (`config.py:406-407`); parametrized regression tests for ANSI escape, `\n`, `\r`, `\t`, zero-width control chars raise at schema and fail closed with `ConfigError` through trusted `load_config` (commit `dbaa4dc`) |

**Score:** 6/6 truths verified (0 present, behavior-unverified)

### Verification Commands (single phase-scoped run)

| Command | Result |
|---------|--------|
| `.venv/bin/python -m pytest tests/unit/test_stable_memory_identity.py tests/unit/test_cli_trust.py tests/unit/test_memory.py tests/unit/test_config.py tests/unit/test_cli.py -q` | 241 passed in 5.83s |
| `.venv/bin/ruff check src tests` | All checks passed |
| `.venv/bin/ruff format --check src tests` | 101 files already formatted |
| `.venv/bin/python -m mypy --strict` on 7 phase source/test files | Success: no issues found in 7 source files |

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `src/jackagent/core/memory.py` — `resolve_bank_with_source` | Source-aware resolver | ✓ VERIFIED | Frozen `BankIdentity` return; explicit > identity > workspace precedence |
| `src/jackagent/core/memory.py` — `BankIdentity` | Result type | ✓ VERIFIED | Frozen dataclass, `bank_id` + `source` |
| `src/jackagent/core/memory.py` — `BankSource` | Source literal | ✓ VERIFIED | `Literal["explicit", "project_identity", "workspace"]` |
| `src/jackagent/core/memory.py` — `PROJECT_IDENTITY_BANK_PREFIX` | Identity prefix | ✓ VERIFIED | `"jackagent-project-"`; `PROJECT_IDENTITY_HASH_CHARS = AUTO_BANK_HASH_CHARS` (12) |
| `src/jackagent/core/memory.py` — `MemoryService.bank_identity` | Service accessor | ✓ VERIFIED | Property returning frozen result; `_bank_id` kept synced in `__init__`/`rebind` |
| `src/jackagent/config.py` — `MemoryConfig.project_identity` | Config field | ✓ VERIFIED | Strict validator: blank/edge-whitespace/nonprintable/>256 rejected |
| `src/jackagent/cli.py` — memory status Bank 来源 output | Source label | ✓ VERIFIED | `Bank 来源：{BANK_SOURCE_LABELS[...]}` with all three labels |
| `src/jackagent/mcp/manager.py` — `_resolve_url` | Source-aware substitution | ✓ VERIFIED | Substitutes only `resolve_bank_with_source(...).bank_id` |
| `src/jackagent/security/trust.py` — identity trust consequence | Disclosure | ✓ VERIFIED | `memory.project_identity` in `PRIORITY_CONFIG_KEYS` + `_CONFIG_CONSEQUENCES` |
| `tests/unit/test_stable_memory_identity.py` | Identity/routing tests | ✓ VERIFIED | 270 lines, 7+ parametrized deterministic tests, real TOML loading via `load_config` |

All 10 declared artifacts pass `verify.artifacts` (all_passed: true, 10/10); `MemoryService`, `memory status`, and `McpManager` import and call the resolver (wiring confirmed by grep, not just imports).

### Key Link Verification

`gsd_run query verify.key-links` reported 0/4 ("Target not referenced in source"). The tool's bare-path fallback checks literal `src/...py` path containment inside the FROM file; Python module imports (`from jackagent.core.memory import ...`) never contain that literal, so this is a heuristic false-negative class for Python projects. Manual wiring verification:

| From | To | Via | Status | Details |
|------|----|----|--------|---------|
| `src/jackagent/config.py` | `src/jackagent/core/memory.py` | trust-accepted `MemoryConfig.project_identity` | WIRED | `memory.py:12` imports `MemoryConfig` from `jackagent.config`; resolver reads `config.project_identity` (`memory.py:60-66`); `load_config` merges the project layer only when `trust.loads_config` and `_is_current_project` (`config.py:648-670`) |
| `src/jackagent/core/memory.py` | `src/jackagent/cli.py` | `resolve_bank_with_source` `BankIdentity` | WIRED | `cli.py:40` imports `resolve_bank_with_source` + `BANK_SOURCE_LABELS` from `jackagent.core.memory`; `memory_status` uses the result at `cli.py:991-1000` |
| `src/jackagent/core/memory.py` | `src/jackagent/mcp/manager.py` | `resolve_bank_with_source().bank_id` | WIRED | `manager.py:23` imports the resolver; `_resolve_url` (`manager.py:273-275`) substitutes `.bank_id` into `{bank_id}` |
| `src/jackagent/security/trust.py` | `src/jackagent/config.py` | exact-bytes project trust gate | WIRED | `config.py:29` imports `project_trust`; `load_config` loads the project layer from the confirmed `trust.raw` bytes only when `loads_config`, otherwise leaves identity unset |

### Data-Flow Trace (Level 4)

| Artifact | Data Variable | Source | Produces Real Data | Status |
|----------|--------------|--------|--------------------|--------|
| `resolve_bank_with_source` | `config.bank` / `config.project_identity` | Layered TOML via real `load_config` (tests write real `.jackagent/config.toml` files and load through the real loader) | Yes | ✓ FLOWING |
| `MemoryService.bank_id` | `self._bank_identity.bank_id` | Same resolver result | Yes | ✓ FLOWING |
| CLI `memory status` output | `bank_identity` | `_load_config(ctx).config.memory` + `Path.cwd()` | Yes | ✓ FLOWING |
| MCP `_resolve_url` | `bank` | `self._config.memory` + `self._workspace` | Yes | ✓ FLOWING |

No static fallbacks, no hardcoded bank IDs, no mock-sourced production values. The `_StubMemoryService` in `test_memory_status_reports_bank_source` replaces only connection checks; the asserted Bank/source output is produced by the real resolver path before the service is constructed.

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Explicit precedence end-to-end | `pytest .../test_stable_memory_identity.py::test_explicit_bank_beats_project_identity_and_workspace` (within scoped run) | passed | ✓ PASS |
| Identity stable across paths + rebind | `test_project_identity_bank_is_stable_across_resolved_paths_and_rebind` (within scoped run) | passed | ✓ PASS |
| Move/clone reconfirmation lifecycle | `test_cli_trust.py::test_moved_or_cloned_identity_config_requires_path_reconfirmation` (within scoped run) | passed | ✓ PASS |
| Untrusted/changed fallback | `test_untrusted_identity_config_falls_back_to_workspace_bank`, `test_changed_identity_config_falls_back_until_reconfirmed` (within scoped run) | passed | ✓ PASS |
| Source parity runtime/CLI/MCP | `test_memory_status_reports_bank_source`, `test_mcp_url_substitutes_identity_bank` (within scoped run) | passed | ✓ PASS |
| Control-char injection rejected | parametrized `test_identity_rejects_nonprintable_characters` (within scoped run) | passed | ✓ PASS |
| Workspace fallback unchanged | `test_missing_or_blank_identity_preserves_workspace_bank` (within scoped run) | passed | ✓ PASS |

All named tests are inside the single phase-scoped suite run (241 passed); no suite re-runs were performed.

### Probe Execution

No probes declared (`scripts/*/tests/probe-*.sh` absent; PLAN/SUMMARY declare pytest/ruff/mypy gates only). Not applicable.

### Requirements Coverage

| Requirement | Source Plan | Description | Status | Evidence |
|-------------|------------|-------------|--------|----------|
| IDENT-01 | 02-01-PLAN | 用户显式配置的 Memory Bank 优先于自动解析结果 | ✓ SATISFIED | Truth 1: resolver precedence + resolver/service/CLI/MCP tests |
| IDENT-02 | 02-01-PLAN | 配置了可信 Project Identity 后，项目目录移动或克隆到新路径仍解析到同一个 Memory Bank | ✓ SATISFIED | Truth 2: path/rebind stability test + clone reconfirmation lifecycle test |
| IDENT-03 | 02-01-PLAN | 没有 Project Identity 时，Memory Bank 继续按 Workspace 路径确定性派生 | ✓ SATISFIED | Truth 3: fallback parity test; legacy `resolve_bank` untouched (golden master) |
| IDENT-04 | 02-01-PLAN | 不可信项目配置无法把 Memory Bank 重定向到攻击者选择的 bank | ✓ SATISFIED | Truth 4: untrusted/changed fallback tests; attacker values absent from effective output; no trust record persisted |

REQUIREMENTS.md maps exactly IDENT-01..04 to Phase 2; the PLAN declares all four. **No orphaned requirements.** (`VAL-04` also references this behavior but maps to Phase 4 acceptance, out of Phase 2 scope.)

### Anti-Patterns Found

| File | Line | Pattern | Severity | Impact |
|------|------|---------|----------|--------|
| (none) | — | — | — | No debt markers (`TBD`/`FIXME`/`XXX`/`TODO`/`HACK`), placeholders, or stub returns in any of the 7 phase files. `todo` matches in `config.py` are tool-group names, not debt markers. |

### Commits

| Commit | Subject | Valid |
|--------|---------|-------|
| `d43969b` | feat(02-01): add source-aware Memory Bank identity resolution | ✓ |
| `3e993e9` | feat(02-01): disclose identity trust consequences and lifecycle safety | ✓ |
| `dbaa4dc` | fix(02): harden identity prompt validation (CR-01) | ✓ |

### Decision Coverage

Decision coverage: skipped — no `*-CONTEXT.md` exists for this phase; no decisions to check.

### Open Review Item (Informational)

IN-01 (`MemoryService` redundant mutable `_bank_id` copy) remains dispositioned `open` in `02-REVIEW-DISPOSITION.md` — info severity, does not affect goal achievement; `_bank_id` is currently kept synchronized in both `__init__` and `rebind`.

### Human Verification Required

None. All must-have behaviors are deterministic and CLI/unit-test bound; the plan's validation contract states all phase behaviors have automated verification, and no `<verify><human-check>` blocks were deferred. No live-service, real-time, or visual-appearance items are within this phase's must-haves.

### Gaps Summary

No gaps. All four ROADMAP Success Criteria, all five PLAN truths, and the post-review hardening are implemented, wired, and behaviorally proven by deterministic tests. Static gates (ruff check/format, strict mypy on the phase files) pass. The phase goal is achieved.

---

_Verified: 2026-12-27T12:18:23Z_
_Verifier: the agent (gsd-verifier)_
