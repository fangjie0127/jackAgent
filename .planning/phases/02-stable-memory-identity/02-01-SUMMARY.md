---
phase: 02-stable-memory-identity
plan: 01
subsystem: memory
tags: [memory-bank, identity, trust, config, mcp, hindsight]

# Dependency graph
requires:
  - phase: phase-1-memory-quality
    provides: MemoryService, strict layered TOML config, path+content project trust gate
provides:
  - Source-aware Bank resolver (BankIdentity, resolve_bank_with_source) with explicit > Project Identity > Workspace precedence
  - Project-only memory.project_identity config field with strict validation and global/CLI layer rejection
  - Bank 来源 CLI output distinguishing 显式配置 / Project Identity / Workspace 派生
  - Trust-change disclosure for memory.project_identity ownership consequence
affects: [phase-3-recall-governance, phase-4-observability, mcp-url-routing]

# Actuals (#2632)
actuals:
  tokens: 6428
  tasks: 2
  commits: 2

# Tech tracking
tech-stack:
  added: []
  patterns:
    - source-aware identity resolver feeding runtime, CLI, and MCP consumers
    - trust-gated project-only config key rejection outside the project layer

key-files:
  created:
    - tests/unit/test_stable_memory_identity.py
  modified:
    - src/jackagent/core/memory.py
    - src/jackagent/config.py
    - src/jackagent/cli.py
    - src/jackagent/mcp/manager.py
    - src/jackagent/security/trust.py
    - tests/unit/test_cli_trust.py

key-decisions:
  - "Resolution precedence: nonblank bank != auto (explicit) > trusted project_identity > unchanged Workspace SHA-256 derivation"
  - "Identity-derived Bank uses jackagent-project- prefix with the same 12-character digest length as Workspace Banks"
  - "memory.project_identity is rejected in global config and CLI overrides; only trusted project bytes may populate it"
  - "Blank/whitespace identity defensively falls back to Workspace derivation in the resolver while the schema rejects it"

patterns-established:
  - "Single source of Bank truth: MemoryService.bank_identity consumed by status and MCP {bank_id} substitution"

requirements-completed: [IDENT-01, IDENT-02, IDENT-03, IDENT-04]

coverage:
  - id: D1
    description: "Explicit bank wins over Project Identity and Workspace in resolver, service, CLI status, and MCP"
    requirement: IDENT-01
    verification:
      - kind: unit
        ref: "tests/unit/test_stable_memory_identity.py#test_explicit_bank_beats_project_identity_and_workspace"
        status: pass
    human_judgment: false
  - id: D2
    description: "Trusted identity Bank is stable across resolved paths, service rebind, and moved/clone after path reconfirmation"
    requirement: IDENT-02
    verification:
      - kind: unit
        ref: "tests/unit/test_stable_memory_identity.py#test_project_identity_bank_is_stable_across_resolved_paths_and_rebind"
        status: pass
      - kind: unit
        ref: "tests/unit/test_cli_trust.py#test_moved_or_cloned_identity_config_requires_path_reconfirmation"
        status: pass
    human_judgment: false
  - id: D3
    description: "Missing or blank identity preserves the exact Workspace Bank algorithm and reports Workspace 派生"
    requirement: IDENT-03
    verification:
      - kind: unit
        ref: "tests/unit/test_stable_memory_identity.py#test_missing_or_blank_identity_preserves_workspace_bank"
        status: pass
    human_judgment: false
  - id: D4
    description: "Untrusted and changed project configs cannot populate identity or redirect the Bank; fallback and disclosure are observable"
    requirement: IDENT-04
    verification:
      - kind: unit
        ref: "tests/unit/test_stable_memory_identity.py#test_untrusted_identity_config_does_not_populate_memory_config"
        status: pass
      - kind: unit
        ref: "tests/unit/test_cli_trust.py#test_untrusted_identity_config_falls_back_to_workspace_bank"
        status: pass
      - kind: unit
        ref: "tests/unit/test_cli_trust.py#test_changed_identity_config_falls_back_until_reconfirmed"
        status: pass
      - kind: unit
        ref: "tests/unit/test_cli_trust.py#test_config_trust_discloses_identity_consequence"
        status: pass
    human_judgment: false
  - id: D5
    description: "Project-only schema guard rejects identity in global and CLI layers and fails closed on malformed values"
    verification:
      - kind: unit
        ref: "tests/unit/test_stable_memory_identity.py#test_project_identity_schema_is_project_only_and_fail_closed"
        status: pass
    human_judgment: false
  - id: D6
    description: "Runtime, memory status source output, and MCP URL substitution share one resolver result"
    verification:
      - kind: unit
        ref: "tests/unit/test_stable_memory_identity.py#test_memory_status_reports_bank_source"
        status: pass
      - kind: unit
        ref: "tests/unit/test_stable_memory_identity.py#test_mcp_url_substitutes_identity_bank"
        status: pass
    human_judgment: false

# Metrics
duration: 6min
completed: 2026-12-27
status: complete
---

# Phase 2 Plan 01: Stable Memory Identity Summary

**Source-aware Memory Bank resolution (explicit > trusted Project Identity > Workspace) wired through runtime, CLI status, MCP URLs, and trust disclosure.**

## Performance

- **Duration:** 6 min
- **Started:** 2026-12-27T11:17:22Z
- **Completed:** 2026-12-27T11:23:10Z
- **Tasks:** 2/2
- **Files modified:** 7

## Accomplishments
- Added `resolve_bank_with_source` returning a frozen `BankIdentity` (bank_id + source) with precedence explicit > Project Identity > Workspace; `MemoryService.bank_identity` exposes the full result
- Added project-only `memory.project_identity` (nonempty, no edge whitespace, ≤256 chars, exact bytes hashed) rejected with typed errors in global and CLI layers
- `memory status` now prints `Bank 来源：` with 显式配置 / Project Identity / Workspace 派生; MCP `_resolve_url` substitutes only the resolved bank ID
- Trust priority ordering and `config trust` output disclose `memory.project_identity` Bank-ownership consequence and its untrusted inactivity
- Lifecycle tests prove moved/cloned checkouts stay on the unchanged Workspace Bank until exact-bytes reconfirmation at the new path, then resolve to the same identity Bank

## Task Commits

Each task was committed atomically:

1. **Task 1: Source-aware Bank identity resolver and consumers** - `d43969b` (feat)
2. **Task 2: Disclose identity trust consequences and lifecycle safety** - `3e993e9` (feat)

## Files Created/Modified
- `src/jackagent/core/memory.py` - BankSource/BankIdentity, PROJECT_IDENTITY_BANK_PREFIX, resolver, service identity accessor
- `src/jackagent/config.py` - project_identity field, validators, global/CLI layer rejection, TOML doc comments
- `src/jackagent/cli.py` - Bank 来源 status output through the shared resolver
- `src/jackagent/mcp/manager.py` - source-aware `{bank_id}` URL substitution
- `src/jackagent/security/trust.py` - priority key + consequence disclosure
- `tests/unit/test_stable_memory_identity.py` - 7 deterministic identity/routing tests (created)
- `tests/unit/test_cli_trust.py` - 4 trust lifecycle/disclosure tests + source-aware stub

## Decisions Made
- Kept `resolve_bank` as a compatibility wrapper; all consumers now route through `resolve_bank_with_source`
- Identity hashing uses the exact configured string (no trim/case-fold/normalization); validation owns formatting rules
- No migration of existing Workspace Banks; explicit bank config remains the user-directed continuity mechanism

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered

- Sandbox blocks socket binding for `tests/unit/test_mcp_manager.py::test_url_template_and_header_env_expansion` and `::test_streamable_http_transport_discovers_and_calls_tools` (PermissionError on 127.0.0.1 bind, failing before manager code runs). Out of plan scope; unrelated to these changes. All other MCP manager tests (10) pass.
- Initial implementation removed the internal `_bank_id` attribute still referenced by MemoryService internals (Rule 1 bug caught by existing suite); fixed by keeping `_bank_id` synced from `_bank_identity` in constructor and rebind.

## Verification Evidence

- `pytest tests/unit/test_stable_memory_identity.py` - 7 passed
- `pytest tests/unit/test_cli_trust.py` - 59 passed
- `pytest tests/unit/test_stable_memory_identity.py tests/unit/test_cli_trust.py tests/unit/test_memory.py tests/unit/test_config.py tests/unit/test_cli.py` - 236 passed
- `pytest test_config_trust.py test_trust_ui.py test_mcp_manager.py` (non-socket) - 11 + 10 passed
- `ruff check src tests` - pass
- `ruff format --check src tests` - 101 files already formatted
- No dependency changes; no live Hindsight required

## User Setup Required

None.

## Known Stubs

None.

## Next Steps

- Phase 3 (governance/recall) and Phase 4 (observability) remain out of scope for this plan.

## Self-Check: PASSED

- All 7 created/modified files exist on disk.
- Commits `d43969b` and `3e993e9` are ancestors of HEAD.
