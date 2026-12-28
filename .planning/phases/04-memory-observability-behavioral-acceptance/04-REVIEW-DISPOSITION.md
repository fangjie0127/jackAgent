---
phase: 04-memory-observability-behavioral-acceptance
recorded: 2026-12-29
titles:
  CR-01: "Credential gate bypass — common secret label spellings reach the memory backend verbatim"
  WR-01: "Governance audit sessions pollute the workspace session list and can hijack `--continue`"
  WR-02: "History reconstruction can emit `AIMessage(tool_calls=...)` without matching tool results"
  WR-03: "`sessions show` does not render the phase's new memory audit fields"
  WR-04: "Already-defended-elsewhere — `_probe_capabilities` exception handler defends against nothing"
  IN-01: "Dead code — `_check_memory`'s `service=None` branch is no longer reachable"
  IN-02: "Dead code — unreachable `except MemoryGovernanceValidationError` in `memory_list`"
  IN-03: "Redaction inconsistency — search output prints raw bank ID"
  IN-04: "Deprecated `asyncio.get_event_loop()` in the synchronous governance adapter"
---

# Phase 4: Code Review Disposition

One row per finding from 04-REVIEW.md. Edit the Disposition column by hand to record a decision (open | fixed | skipped | deferred); the orchestrator reconciles this ledger on re-reviews.

| Finding | Severity | Disposition | Source |
|---------|----------|-------------|--------|
| CR-01 | critical | open | 04-REVIEW.md |
| WR-01 | warning | open | 04-REVIEW.md |
| WR-02 | warning | open | 04-REVIEW.md |
| WR-03 | warning | open | 04-REVIEW.md |
| WR-04 | warning | open | 04-REVIEW.md |
| IN-01 | info | open | 04-REVIEW.md |
| IN-02 | info | open | 04-REVIEW.md |
| IN-03 | info | open | 04-REVIEW.md |
| IN-04 | info | open | 04-REVIEW.md |

Dispositions: `open` (needs a decision), `fixed` (applied and verified), `skipped` (explicitly not applied), `deferred` (moved to a follow-up — name it in Source).
