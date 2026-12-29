# Roadmap: jackAgent

## Overview

This milestone upgrades the existing Hindsight integration from raw-message retention into a governed memory system. The work moves vertically from durable, sanitized retention to stable project identity, then to safe recall and explicit lifecycle governance, and finishes with operational observability and CLI-bound behavioral acceptance. Existing CLI, approval, workspace, Hindsight, and observability capabilities are treated as validated brownfield foundations and are not re-planned.

## Phases

- [x] **Phase 1: Durable Retention & Write Safety** - Retain only sanitized, atomic durable facts through both automatic and model-triggered paths. (completed 2026-12-27)
- [x] **Phase 2: Stable Memory Identity** - Resolve Memory Banks through explicit config, stable Project Identity, and safe Workspace fallback. (completed 2026-12-27)
- [x] **Phase 3: Safe Recall & Memory Governance** - Make recall untrusted and give users explicit, auditable lifecycle control over memories. (completed 2026-12-28)
- [x] **Phase 4: Memory Observability & Behavioral Acceptance** - Expose effective memory state and prove quality, safety, identity, governance, and pollution defenses at the CLI boundary. (completed 2026-12-29)

## Phase Details

### Phase 1: Durable Retention & Write Safety
**Goal**: Users accumulate reusable project knowledge without storing raw conversations, throwaway context, secrets, or oversized unsafe content.
**Mode**: mvp
**Depends on**: Nothing (first phase)
**Requirements**: RET-01, RET-02, RET-03, RET-04, RET-05, SAFE-01, SAFE-02, SAFE-03, SAFE-04
**Success Criteria** (what must be TRUE):
  1. After a normal turn containing both durable project facts and temporary details, Memory list/search shows only self-contained atomic Durable Facts—not raw user messages, assistant replies, temporary paths, or tool output.
  2. A user's explicit "remember this" instruction enters retention with priority and becomes retrievable with normalized provenance.
  3. Durable retention is the configured default, while complete user-plus-assistant raw retention is available only through an explicit debug or migration mode.
  4. Automatic retain and model-triggered `hindsight_retain` both sanitize secrets, enforce length and suspected-credential rejection, normalize source labels, and preserve the model-trigger path's existing write-risk approval behavior.
**Plans**: 1/1 plans complete (executed as quick task `261227-juk`)

Plans:
- [x] 01-01-PLAN.md — Implement durable, sanitized retention through automatic and model-triggered write paths.

### Phase 2: Stable Memory Identity
**Goal**: Memory Bank ownership remains stable and safe across explicit configuration, project movement or cloning, and Workspace-only fallback.
**Mode**: mvp
**Depends on**: Phase 1
**Requirements**: IDENT-01, IDENT-02, IDENT-03, IDENT-04
**Success Criteria** (what must be TRUE):
  1. An explicitly configured Memory Bank always wins over automatic identity resolution and Workspace derivation.
  2. A project with trusted Project Identity resolves to the same Memory Bank after its directory moves or is cloned to a new path.
  3. A project without Project Identity continues to use deterministic Workspace-path derivation as the zero-configuration fallback.
  4. An untrusted project configuration cannot redirect memory to an attacker-selected Bank; the CLI/testable resolution result shows rejection or safe fallback.
**Plans**: 1/1 plans complete

Plans:
- [x] 02-01-PLAN.md — Implement trust-gated, source-aware Memory Bank identity routing across config, runtime, CLI, MCP, and trust disclosure.

### Phase 3: Safe Recall & Memory Governance
**Goal**: As a CLI user, I want to inspect, search, delete or explicitly clear Memory while recall remains untrusted context, so that stored knowledge can be governed without gaining tool authority or disrupting execution.
**Mode**: mvp
**Depends on**: Phase 1
**Requirements**: SAFE-05, SAFE-06, SAFE-07, GOV-01, GOV-02, GOV-03, GOV-04, GOV-05, GOV-06
**Success Criteria** (what must be TRUE):
  1. Users can list and query the current Memory Bank and see stable IDs, provenance, timestamps, and content previews for each result.
  2. Users can delete one memory without affecting others, and can clear the whole Bank only after explicit confirmation; the resulting audit events are distinguishable.
  3. When the backend does not support a governance operation, the CLI reports it as unsupported and does not pretend that deletion or clearing succeeded.
  4. Recall is injected as separately marked untrusted context with provenance, and a memory claiming prior authorization or user intent cannot by itself authorize write, exec, or network operations.
  5. When Hindsight is unavailable or fails, the current turn continues with a distinguishable memory-degradation warning.
**Plans**: 4/4 plans complete (3 executed; 03-04 gap closure pending)

Plans:
**Wave 1**
- [x] 03-01-PLAN.md — Safe untrusted recall provenance and authorization isolation

**Wave 2** *(blocked on Wave 1 completion)*
- [x] 03-02-PLAN.md — Observable Hindsight degradation without failing the Turn

**Wave 3** *(blocked on Wave 2 completion)*
- [x] 03-03-PLAN.md — Memory governance CLI, safe deletion, clear confirmation, and distinct audits

**Wave 4** *(gap closure; blocked on Wave 3 completion)*
- [x] 03-04-PLAN.md — Close GOV-03 with provider-backed logical invalidation and honest audits

### Phase 4: Memory Observability & Behavioral Acceptance
**Goal**: As a CLI user, I want to see doctor and session audits expose memory retention, recall provenance, Bank identity, and degradation behavior as separately understandable outcomes, so that I can diagnose effective memory behavior while deterministic CLI-bound acceptance proves retention quality, identity, governance, safety, and pollution defense.
**Mode**: mvp
**Depends on**: Phase 1, Phase 2, Phase 3
**Requirements**: OBS-01, OBS-02, OBS-03, OBS-04, VAL-01, VAL-02, VAL-03, VAL-04, VAL-05, VAL-06
**Success Criteria** (what must be TRUE):
  1. Doctor reports Hindsight reachability, effective Bank identity/state, governance capability support, and failed-service degradation as separately understandable outcomes.
  2. Retain audit exposes candidate, retained, discarded, and final-write-size counts, while recall audit exposes Bank, hit count, injected size, and provenance availability.
  3. Existing `--no-memory`, Memory status, Memory search, and doctor CLI behavior remains backward compatible.
  4. Deterministic CLI-bound acceptance tests run without a live Hindsight service and prove that secrets and temporary content do not enter default Memory while durable content does.
  5. Acceptance tests prove explicit-config, Project-Identity, Workspace-fallback, and untrusted-config identity behavior; governance list/delete/clear/confirmation/unsupported behavior; and that malicious recall cannot bypass Approval Policy or high-risk tool controls.
**Plans**: 3/3 plans complete

Plans:
**Wave 1**
- [x] 04-01-PLAN.md — Retention candidate/retained/discarded metrics and recall provenance metrics across Session JSONL and trace audits (OBS-02, OBS-03)

**Wave 2** *(blocked on Wave 1 completion)*
- [x] 04-02-PLAN.md — Decomposed doctor memory diagnostics and backward-compatible CLI surface (OBS-01, OBS-04)
- [x] 04-03-PLAN.md — Deterministic CLI-bound acceptance suites for retention quality, identity, governance, and approval isolation (VAL-01..VAL-06)

## Progress

**Execution Order:**
Phases execute in numeric order: 1 → 2 → 3 → 4

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 1. Durable Retention & Write Safety | 1/1 | Complete    | 2026-12-27 |
| 2. Stable Memory Identity | 1/1 | Complete    | 2026-12-27 |
| 3. Safe Recall & Memory Governance | 4/4 | Complete    | 2026-12-28 |
| 4. Memory Observability & Behavioral Acceptance | 3/3 | Complete    | 2026-12-29 |
