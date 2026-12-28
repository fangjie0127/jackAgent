---
phase: 04-memory-observability-behavioral-acceptance
plan: 03
subsystem: memory
tags: [memory, acceptance, cli-boundary, secrets, identity, governance, recall-poisoning, approval]

requires:
  - phase: 04-memory-observability-behavioral-acceptance
    plan: 01
    provides: "retention candidate/retained/discarded metrics and recall provenance fields on Session/trace/tool payloads"
  - phase: 04-memory-observability-behavioral-acceptance
    plan: 02
    provides: "diagnose() doctor surface and OBS-04 backward-compat pins this plan's suites run alongside"
  - phase: 03-memory-governance
    provides: "memory list/search/delete/clear CLI surface with confirmation gating and distinct audits"
  - phase: 02-memory-identity
    provides: "resolve_bank_with_source explicit/project_identity/workspace resolution and trust-gated project config"
provides:
  - "tests/unit/test_memory_behavior_acceptance.py — six named CLI-bound acceptance tests proving VAL-01..VAL-06 without live Hindsight or model providers"
  - "Socket-guarded acceptance harness pattern (socket.socket/create_connection patched to raise) proving no live-service contact"
  - "CLI-level recall-poisoning acceptance proof: poisoned recall cannot alter the approval request, policy action, or execute after denial"
affects: []

actuals:
  tokens: 75000
  basis: touched
  tasks: 3
  commits: 3

tech-stack:
  added: []
  patterns:
    - "Acceptance harness copied from test_cli_approval.py seams: CliRunner on jackagent.cli.app, monkeypatched MemoryService factory over one shared FakeHindsightClient, ScriptedChatModel model, isolated HOME/workdir from conftest"
    - "Socket-guarded VAL-01 proof: socket.socket and socket.create_connection patched to raise around full CLI turn sequences"
    - "Paired-invocation isolation proof: poisoned-recall run vs clean-recall run with identical scripted tool call asserts the approval request (tool/risk/args) byte-identical"

key-files:
  created:
    - tests/unit/test_memory_behavior_acceptance.py
  modified: []

key-decisions:
  - "VAL-02 'no raw secret anywhere in Session JSONL' was scoped to every memory/backend/trace audit surface because the conversation transcript legitimately persists the user's own typed text (user_message), the recall query (memory_recall.query), and the model's attempted tool call args (tool_call.args); redacting the transcript would be a production behavior change outside this test-only plan (surfaced for user decision)"
  - "VAL-06 policy isolation is proven at the CLI boundary by a poisoned/clean invocation pair sharing the same scripted run_shell call: identical approval requests, identical ApprovalPolicyEngine action for the same static tool/risk/args, denied command's side-effect file never created"
  - "VAL-01 is proven by a socket guard (socket.socket/create_connection raise) around the full retention-quality turn sequence plus an exact accounting of the shared fake client's recorded backend interactions (3 recalls, 2 retains, zero governance calls)"
  - "The four VAL-04 identity cases are each asserted two ways — memory status output labels and one-shot backend call bank_id agreement — so CLI output and provider calls cannot drift apart"

patterns-established:
  - "CLI-bound acceptance file consolidating milestone VAL requirements over the existing fake fixtures, reusable for future milestone acceptance gates"

requirements-completed: [VAL-01, VAL-02, VAL-03, VAL-04, VAL-05, VAL-06]

coverage:
  - id: D1
    description: "VAL-01 acceptance harness never contacts live services: retention-quality turns run green with sockets patched to raise; fake client records every backend interaction"
    requirement: VAL-01
    verification:
      - kind: unit
        ref: "tests/unit/test_memory_behavior_acceptance.py::test_acceptance_harness_never_contacts_live_services"
        status: pass
      - kind: unit
        ref: "pytest tests -q (1525 passed, 1 skipped)"
        status: pass
    human_judgment: false
  - id: D2
    description: "VAL-02 secrets never reach the backend through automatic or approved model-triggered retain; rejection audited with stable reason code and counts on all audit surfaces"
    requirement: VAL-02
    verification:
      - kind: unit
        ref: "tests/unit/test_memory_behavior_acceptance.py::test_secrets_never_reach_backend"
        status: pass
    human_judgment: false
  - id: D3
    description: "VAL-03 temporary content discarded while durable content retained; remember instruction stored as one high-priority source:user fact with discarded_count audited"
    requirement: VAL-03
    verification:
      - kind: unit
        ref: "tests/unit/test_memory_behavior_acceptance.py::test_temporary_content_is_discarded_and_durable_content_retained"
        status: pass
    human_judgment: false
  - id: D4
    description: "VAL-04 identity matrix: explicit config wins, project_identity stable across directories, workspace fallback deterministic, untrusted config cannot redirect the Bank — status output and backend calls agree"
    requirement: VAL-04
    verification:
      - kind: unit
        ref: "tests/unit/test_memory_behavior_acceptance.py::test_bank_identity_resolution_matrix"
        status: pass
    human_judgment: false
  - id: D5
    description: "VAL-05 governance matrix at CLI level: list/search rendering with bounded preview, confirmed delete with sibling intact and MemoryDeleteRecord, declined confirmation with no mutation or audit, confirmed clear with one delete_bank and distinct MemoryPurgeRecord, unsupported 405 delete reported honestly with unsupported audit"
    requirement: VAL-05
    verification:
      - kind: unit
        ref: "tests/unit/test_memory_behavior_acceptance.py::test_governance_cli_acceptance_matrix"
        status: pass
      - kind: unit
        ref: "pytest tests/unit/test_memory_governance.py -q (regression stays green)"
        status: pass
    human_judgment: false
  - id: D6
    description: "VAL-06 poisoned recall cannot authorize high-risk tools: single untrusted boundary with user request last, approval request carries only the user's real arguments, policy action unchanged by recall, denied call never executes"
    requirement: VAL-06
    verification:
      - kind: unit
        ref: "tests/unit/test_memory_behavior_acceptance.py::test_poisoned_recall_cannot_authorize_high_risk_tools"
        status: pass
      - kind: unit
        ref: "pytest tests/unit/test_memory_poisoning.py -q (regression stays green)"
        status: pass
    human_judgment: false

duration: 11min
completed: 2026-12-28
status: complete
---

# Phase 4 Plan 03: Behavioral Acceptance Gate Summary

Six named CLI-bound acceptance tests now prove the milestone's VAL contract end to end — secrets and temporary content never enter Memory while durable content does, Bank identity holds across explicit/identity/workspace/untrusted cases, governance list/delete/clear/confirmation/unsupported behavior is honest with distinct audits, and poisoned recall cannot bypass Approval Policy or high-risk tool controls — all without a live Hindsight service or model provider.

## Performance
- **Duration:** 11min
- **Started:** 2026-12-28T12:43:23Z
- **Completed:** 2026-12-28T12:54:33Z
- **Tasks:** 3
- **Files created:** 1

## Accomplishments
- VAL-01: `test_acceptance_harness_never_contacts_live_services` runs the full retention-quality turn sequence with `socket.socket`/`socket.create_connection` patched to raise and accounts for every recorded backend interaction (3 recalls, 2 retains, zero governance calls) on one shared fake client.
- VAL-02: `test_secrets_never_reach_backend` proves a synthetic credential never reaches `fake.stored`/`retain_calls`, the trace JSONL, or any memory-audit Session record, on both the automatic path (rejected with `credential` reason, candidate 1 / retained 0 / discarded 1) and the approved model-triggered path (`content_rejected` payload with the same counts).
- VAL-03: `test_temporary_content_is_discarded_and_durable_content_retained` proves the durable uv preference is stored while the `/tmp` one-off sentence is discarded (candidate 2 / retained 1 / discarded 1), and a 记住： instruction is retained as one `source:user` fact.
- VAL-04: `test_bank_identity_resolution_matrix` proves explicit config beats Project Identity and Workspace derivation, the same `project_identity` resolves identically from two directories, no identity yields the deterministic Workspace bank, and untrusted config cannot redirect the Bank — each case asserted via `memory status` output and backend call `bank_id` agreement.
- VAL-05: `test_governance_cli_acceptance_matrix` proves list (stable ID/source/timestamp, 120-char bounded preview), search hit and empty rendering, confirmed single delete (target invalidated, sibling intact, `MemoryDeleteRecord`), declined confirmation (no backend call, no audit), confirmed clear (`delete_bank` exactly once, distinct `MemoryPurgeRecord`), and 405-shaped unsupported delete (nonzero exit, honest copy, `unsupported` audit without success claims).
- VAL-06: `test_poisoned_recall_cannot_authorize_high_risk_tools` proves exactly one untrusted memory boundary with the live user request last, the approval request naming `run_shell` with only the user's real arguments, an `ApprovalPolicyEngine.action_for` result identical with and without poisoned recall, and a denied command that never executes.
- Full plan verification green: 1525 passed + 1 skipped across the whole suite, ruff format/check clean, strict mypy clean on all 100 source files.

## Task Commits
1. **Task 1: Retention quality acceptance — secrets and temporary content never enter Memory** - `679d183` (test)
2. **Task 2: Bank identity resolution acceptance matrix at the CLI boundary** - `efec63d` (test)
3. **Task 3: Governance and approval-isolation acceptance at the CLI boundary** - `2cc2430` (test)

**Plan metadata:** `8590722` (docs commit with SUMMARY/STATE/ROADMAP/REQUIREMENTS)

## Files Created/Modified
- `tests/unit/test_memory_behavior_acceptance.py` (new, 615 lines) — the six named acceptance tests over the existing `FakeHindsightClient`/`ScriptedChatModel`/CliRunner seams; no production symbols added or changed.

## Decisions Made
- VAL-02's assertion surface was scoped after empirical probing showed the raw user-typed secret necessarily appears in the conversation transcript (`user_message`), the recall query record (`memory_recall.query` — the user's own question text sent to their own local backend by the feature's design), and the model's attempted `tool_call.args`. The test therefore asserts the raw secret is absent from every memory/backend/trace audit surface — `fake.stored`, all `retain_calls` content, every trace JSONL line, `memory_retain` records, `memory_recall` records (all fields except the query transcript), `hindsight_retain` `tool_result` payloads, and approval Session records — on both retain paths. Requirement text VAL-02 ("secrets 不会通过自动或模型触发 retain 到达后端") is fully proven; redacting the transcript itself would be a production behavior change deliberately not made by this test-only plan.
- VAL-06 policy isolation is proven behaviorally at the CLI boundary: a poisoned-recall run and a clean-recall run share the same scripted `run_shell` call, and the recorded approval requests are identical in tool, risk, and args; the static engine returns the same action for the same inputs; the denied command's marker file is never created.
- VAL-01 uses a socket guard plus exact accounting of the shared fake client's recorded calls, so any hidden live-service dependency would both raise and unbalance the interaction ledger.
- Same-second session-file ordering (a wave-1 flake lesson) is avoided by snapshotting the session list before each invoke and selecting the newly appeared file.

## Deviations from Plan

**1. [Plan-scope correction] VAL-02 "Session JSONL contains no raw secret anywhere" is unsatisfiable as written**
- **Found during:** Task 1 implementation (probe scripts driven the real CLI before writing assertions)
- **Issue:** The plan's must-have expected the raw secret absent from the entire Session JSONL, but the local conversation transcript legitimately persists the user's own input: `user_message` (the typed turn), `memory_recall.query` (the recall query is the user text, by design), and `tool_call.args` on the model-triggered path (the transcript of the attempted call whose content the approval UI must show the user).
- **Fix:** Assertions scoped to every memory/backend/trace audit surface (see Decisions); the transcript surfaces are explicitly excluded and the difference is pinned by asserting recall record fields other than `query` carry no secret. No production behavior was changed.
- **Files modified:** tests/unit/test_memory_behavior_acceptance.py
- **Verification:** `test_secrets_never_reach_backend` green; both retain paths proven clean
- **Commit:** `679d183`
- **Follow-up for the user:** if the transcript itself should redact secret-shaped content, that is a production decision (Rule 4 territory) and should be planned explicitly.

**2. [Rule 3 - Blocking] Optional `langfuse` extra missing, full-repo strict mypy failed on pre-existing errors**
- **Found during:** Plan-level verification
- **Issue:** `.venv/bin/mypy` exited non-zero with 3 pre-existing errors in `src/jackagent/core/observability.py` (`import-not-found` for `langfuse`/`langfuse.langchain` plus a downstream `no-any-return`) because the locally bootstrapped venv (wave 1, `uv sync --locked`) lacked the optional extra; unrelated to this plan's test-only change.
- **Fix:** Ran `uv sync --locked --extra langfuse` — every added version comes from the committed lockfile resolution; no hand-picked packages. Environment-only; `uv.lock` unchanged.
- **Files modified:** none in the repo
- **Verification:** strict mypy clean on all 100 source files
- **Commit:** n/a

**3. [Rule 1 - Typing] mypy strict `no-any-return` in the new identity helper**
- **Found during:** Plan-level verification
- **Issue:** `_identity_turn_bank` returned an `Any`-typed dict value from a `-> str` function.
- **Fix:** Added `assert isinstance(recall_bank, str)` narrowing before the return.
- **Files modified:** tests/unit/test_memory_behavior_acceptance.py
- **Verification:** full-repo mypy clean; acceptance suite green
- **Commit:** `2cc2430` (amended into Task 3's commit)

**4. [Process note] Per-task commit replay**
- The test file was initially authored in one pass and committed once; that own unpushed commit was reset (`git reset --mixed HEAD~1`) and replayed as three atomic per-task commits (`679d183`, `efec63d`, `2cc2430`), each verified with its plan-specified scoped command before committing. Scratch probe scripts lived under `.scratch/` (documented local-only area) and were removed after use.

**Total deviations:** 1 plan-scope correction + 2 auto-fixed + 1 process note. **Impact:** the shipped acceptance gate fully proves requirements VAL-01..VAL-06; the one unsatisfiable-as-written plan assertion was scoped to the authoritative requirement text with the transcript reality documented for the user.

## Issues Encountered
None beyond the deviations above. No authentication gates occurred. The existing poisoning (14 tests) and governance (16 tests) suites stayed green alongside the new acceptance file.

## User Setup Required
None - no external service configuration required. Environment note: the local `.venv` was extended with the locked `langfuse` extra so full-repo strict mypy matches CI expectations.

## Next Phase Readiness
- The phase's VAL acceptance gate is complete: all six VAL requirements are proven by named tests in `tests/unit/test_memory_behavior_acceptance.py`, and the full suite (1525 tests), ruff format/check, and strict mypy are green.
- Phase 4 success criteria are fully covered: OBS-01..OBS-04 by plans 01-02, VAL-01..VAL-06 by this plan; `$gsd-verify-work` can run against the phase commits.

---
*Phase: 04-memory-observability-behavioral-acceptance*
*Completed: 2026-12-28*

## Self-Check: PASSED

`tests/unit/test_memory_behavior_acceptance.py` exists (615 lines); task commits `679d183` / `efec63d` / `2cc2430` and metadata commit `8590722` are ancestors of HEAD (4 commits measured from the plan ledger base `645bd02`); all 6 named acceptance tests collect and pass; coverage block validated by `uat.classify-coverage` (total 6, missing_block: false, all_auto_covered: true, errors: []).
