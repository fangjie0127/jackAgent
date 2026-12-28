---
phase: 03
status: pending
created: 2026-12-28
verification: 03-VERIFICATION.md
---

# Phase 03 — Human Acceptance Tests

## Current Test

1. Live invalidation removes the exact memory from active views and recall.

expected: |
  On a disposable Hindsight Bank, successful `memory delete <target-id> --yes`
  reports removal from active recall and retained provider audit copy; the target
  disappears from default list/search and later recall while the sibling remains.

result: pending

## Tests

### 1. Live invalidation excludes target and preserves siblings

expected: |
  Create two memories in a disposable Bank. Delete one by stable memory ID.
  Default list, matching search, and recall exclude only the deleted target;
  the sibling remains listed, searchable, and recallable.

result: pending

### 2. Live repeat delete is idempotent

expected: |
  Re-running `memory delete <same-id> --yes` reports `already_invalidated`,
  does not imply a second provider mutation, and both governance audits record
  actual logical outcomes with zero deleted units.

result: pending

### 3. Logical deletion presentation is visually honest

expected: |
  Successful deletion never says physical “已删除”; it explicitly says the
  provider retains an audit copy. Missing, non-curatable, unsupported,
  unavailable, and malformed-success cases have distinct wording and nonzero exit.

result: pending

### 4. Confirmed clear affects the whole Bank only once

expected: |
  Declining `memory clear` causes no mutation. Explicit confirmation purges the
  disposable Bank once and produces one distinct `memory_purge` audit.

result: pending

### 5. Real outage remains non-disruptive

expected: |
  During a Hindsight outage, the current Turn completes with a distinguishable
  `memory_warning`; no fabricated memory content or successful mutation is shown.

result: pending

## Summary

total: 5
passed: 0
issues: 0
pending: 5
skipped: 0
blocked: 0

## Gaps
