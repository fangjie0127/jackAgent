---
phase: 04-memory-observability-behavioral-acceptance
reviewed: 2026-12-28T17:16:21Z
depth: standard
files_reviewed: 11
files_reviewed_list:
  - src/jackagent/cli.py
  - src/jackagent/core/memory.py
  - src/jackagent/core/memory_retention.py
  - src/jackagent/core/runner.py
  - src/jackagent/core/session.py
  - src/jackagent/tools/memory.py
  - tests/unit/test_cli.py
  - tests/unit/test_memory_behavior_acceptance.py
  - tests/unit/test_memory_observability.py
  - tests/unit/test_runner.py
  - tests/unit/test_tools_memory.py
findings:
  critical: 1
  warning: 4
  info: 4
  total: 9
  necessity: 1
status: issues_found
---

# Phase 04: Code Review Report

**Reviewed:** 2026-12-28T17:16:21Z
**Depth:** standard
**Files Reviewed:** 11
**Status:** issues_found

## Summary

Reviewed the phase 04 changes: retention/recall audit metrics (`memory_retention.py`, `memory.py`, `session.py`, `runner.py`, `tools/memory.py`), doctor decomposition (`cli.py`), and the CLI-bound acceptance suites. Cross-referenced against `memory_governance.py`, `compaction.py`, `config.py`, `redact.py`, `policy.py`, `registry.py`, `observability.py`, and `tests/unit/fakes.py`. No structural-findings or external-reviewer blocks were provided. The necessity rubric (`~/.claude/gsd-core/references/necessity-review.md`) was read and applied.

The phase's own mechanics are solid where I could prove them: the candidate/retained/discarded invariant is enforced at both ends (`RetentionDecision` → `MemoryRetainOutcome` → `Session.append_memory_retain` validation), legacy JSONL lines round-trip with backward-compatible defaults, recall provenance accounting is arithmetically consistent including the zero-hit case, and `sanitize_memory_value` provably destroys forged `【长期记忆】` structure (boundary replacement plus final whitespace collapse leaves no newline the attacker controls). ruff and `mypy --strict` are clean; all 155 tests in the four reviewed test files pass.

The one Critical finding is a proven, reproducible bypass of the credential gate — the exact mechanism this phase's acceptance suite ("secrets never reach backend") is supposed to verify: common label spellings (`api-key`, `APIKEY`, `口令`, traditional `密碼`) are accepted verbatim into the persistent Hindsight bank under default `auto_retain`, with no approval prompt, and the same narrow pattern list is the only thing redacting local traces. The warnings cover audit sessions hijacking `--continue`, history reconstruction that can emit dangling tool calls providers reject, and audit fields that never reach the user-checkable `sessions show` surface.

## Critical Issues

### CR-01: Credential gate bypass — common secret label spellings reach the memory backend verbatim

**File:** `src/jackagent/core/memory_retention.py:31-35`
**Category:** security
**Issue:** `_CREDENTIAL_LABEL_RE` (`api[_ ]?key`, `token`, `密码`, `密钥`, `令牌`, `凭据`, `授权码`, ...) rejects content containing credential labels, and `redact_string` (`src/jackagent/security/redact.py:25-31`) only masks tokens matching narrow prefixes (`sk-`, `ghp_`, `xox`, `AKIA`, `github_pat_`). Together they miss the most common spellings. Verified by executing the shipped code:

```
'记住：项目的 api-key 是 hf_abcdefgh1234567890' -> accepted, fact = '项目的 api-key 是 hf_abcdefgh1234567890'
'记住：项目的 API-KEY 是 hunter2secret'        -> accepted, fact kept verbatim
'记住：数据库口令是 hunter2secret'              -> accepted, fact kept verbatim
'记住：系統密碼是 hunter2secret'                -> accepted, fact kept verbatim
'记住：APIKEY 是 hunter2secret'                -> rejected credential   (only this one is caught)
```

Consequences, all traced end to end:
1. `auto_retain` defaults to true and the auto path (`runner.py:508`, `_retain_turn`) is not approval-gated at all — the secret is persisted to the Hindsight bank with zero user interaction. Under `--approval auto`, the `hindsight_retain` tool path is additionally allowed without prompting (`policy.py:40-46`, `action_for` returns ALLOW for WRITE; `dangerous_reason` is None for memory tools).
2. The same unredacted value lands verbatim in the local session JSONL (`Session.append_tool_call` stores raw args) and in the local trace JSONL — trace redaction relies on the identical narrow `_TOKEN_PATTERNS` list, so `hf_...`/non-`sk-` secrets are written unmasked there too.
3. The acceptance tests pin only "API 密钥" / "api key" / "API token" labels with `sk-`-prefixed values (`test_memory_behavior_acceptance.py:47,150,175`), so the suite passes while the guarantee it names ("secrets never reach backend") is bypassable. Note the test's final secret sweep (lines 229-238) also deliberately excludes `tool_call` records, so session-JSONL leakage is unverified by design.

This regex predates the phase, but the phase's deliverable is precisely the behavioral acceptance gate for this guarantee, and the gate demonstrably does not hold.

**Fix:**
```python
_CREDENTIAL_LABEL_RE = re.compile(
    r"(?i)\bapi(?:[-_ ])?key\b|\bapikey\b|\baccess[-_ ]?key\b|\bsecret[-_ ]?key\b"
    r"|\bprivate[-_ ]?key\b|\btoken\b|\bpassword\b|\bpasswd\b"
    r"|\bcredential\b|\bauthorization\b|\bpasscode\b"
    r"|密码|密碼|口令|密钥|鑰匙|令牌|凭据|憑據|授权码|授權碼"
)
```
Additionally: (a) extend `_TOKEN_PATTERNS` (e.g. `hf_`, `glpat-`, generic `[A-Za-z0-9_-]{24,}` high-entropy runs) since the same list guards trace redaction; (b) add acceptance cases for `api-key` / `APIKEY` / `口令` / traditional-Chinese labels to `test_memory_behavior_acceptance.py`; (c) decide explicitly whether raw tool args may sit in session JSONL and, if not, redact in `Session.append_tool_call`.

## Warnings

### WR-01: Governance audit sessions pollute the workspace session list and can hijack `--continue`

**File:** `src/jackagent/cli.py:716-721`, `src/jackagent/core/session.py:497-520`
**Issue:** `_create_governance_session` creates a real session file (model `memory-governance`) in the shared sessions directory with `cwd=Path.cwd()` and the same `workspace_extra_dirs`, i.e. the identical `workspace_key`. `SessionStore.find_latest`/`list_sessions` have no filter for these audit sessions, so after any `jackagent memory delete` / `memory clear` in a project directory, `jackagent --continue` resolves the audit session as the latest. `root()` then sets `effective_model = "memory-governance"`; `model_config_with_name` (`config.py:271-274`) blindly copies the unknown name, so every subsequent turn fails at model resolution (or silently chats into a bogus empty session where the provider tolerates it). The audit records also clutter `sessions list` / `sessions show`. Pre-existing from phase 03, but in a reviewed file and this phase's acceptance matrix builds directly on the mechanism.

**Fix:** Mark audit sessions in `SessionMeta` (e.g. `audit: bool = False`) or write them to a separate directory, and exclude flagged entries in `find_latest` (and by default in `sessions list`).

### WR-02: History reconstruction can emit `AIMessage(tool_calls=...)` without matching tool results

**File:** `src/jackagent/core/runner.py:124-131`
**Issue:** In the summary path of `history_from_records`, `preserved` keeps `ToolCallRecord`s from the replaced range whose `call_id` is not in `result_ids` — i.e. exactly the calls that never produced a result (a turn that raised between `_start_tool_call` and `_finish_tool_call`, e.g. a model error mid-stream). The reconstructed list then contains an `AIMessage` with `tool_calls` followed by no `ToolMessage`, which OpenAI/Anthropic endpoints reject with 400 ("tool_calls must be followed by tool messages") — permanently breaking every subsequent turn of that resumed session. Compaction itself already treats these records as unsummarizable (`compaction.py:101-102` skips them), which contradicts preserving them in history. Pre-existing; the same dangling sequence also arises in the no-summary path when a turn crashed mid-tool.

**Fix:** Drop calls without results from `preserved` (mirroring `build_compaction_plan`), or synthesize an error `ToolMessage` per dangling call so the message sequence stays provider-valid:
```python
preserved = [
    record
    for record in records
    if isinstance(record, ToolCallRecord)
    and record.ts <= summary.replaced_until
    and record.call_id not in result_ids
]
# then for each preserved call append ToolMessage(status="error", content="调用未完成")
```

### WR-03: `sessions show` does not render the phase's new memory audit fields

**File:** `src/jackagent/cli.py:605-610,634-642`
**Issue:** The phase added `outcome`/`reason`/`candidate_count`/`retained_count`/`discarded_count` to `MemoryRetainRecord` and `provenance_available`/`provenance_missing` to `MemoryRecallRecord` (`session.py:163-184`) — but `_format_session_record` still prints only `bank`/`chars`/`operation_id` for retains and `bank`/`hits`/`injected_chars`/`query` for recalls. A rejected (`reason=credential`) or partially-failed (`outcome=unavailable`, `retained=1` of `2`) retention is indistinguishable from an accepted one in the user-checkable audit surface, weakening the project constraint 可审计性 (memory operations must leave user-checkable records). Memory delete/purge records, by contrast, are fully rendered (lines 611-633), and `test_sessions_show_prints_metadata_and_records` pins the incomplete retain format.

**Fix:** Extend the two branches, e.g.:
```python
f"{record.ts} [记忆写入] bank=... chars={record.chars} outcome={record.outcome} "
f"candidate={record.candidate_count} retained={record.retained_count} "
f"discarded={record.discarded_count}"
# plus reason={...} when not None, and provenance_missing={...} on the recall branch
```

### WR-04: Already-defended-elsewhere — `_probe_capabilities` exception handler defends against nothing

**File:** `src/jackagent/core/memory.py:435-439`
**Category:** necessity
**Issue:** The `try: result = self.list_memories(search_query="", limit=1, offset=0) except Exception as exc: ...` branch cannot execute: `MemoryService.list_memories` is total for these arguments — its entire provider interaction is wrapped in an internal `except Exception` that classifies and returns a result object (`memory.py:531-568`), and the only raising paths (blank query / bad pagination, `memory.py:516-519`) are unreachable with the constant arguments passed. The outer handler runs only on `BaseException`s that must not be caught anyway. (Classified necessity rather than plain dead code because it is a duplicated failure-classification concern already owned by the callee; the rubric's evidence rule is satisfied by the cited call sites.)

**Fix:** Remove the try/except and rely on the `result.state`/`result.reason` switch below; if defensive depth is wanted for future refactors, narrow it to `MemoryGovernanceValidationError` with a comment saying so.

## Info

### IN-01: Dead code — `_check_memory`'s `service=None` branch is no longer reachable

**File:** `src/jackagent/cli.py:1035-1043`
**Issue:** After the doctor decomposition, the sole production caller (`_memory_section_checks`, `cli.py:1167`) always passes a `service`; the previous default-path caller in `doctor` was removed by this phase's diff. The `owned = MemoryService(...); try: return _check_memory(config, owned) ...` recursion now has no caller.
**Fix:** Make `service` a required parameter and delete the owned-service recursion branch.

### IN-02: Dead code — unreachable `except MemoryGovernanceValidationError` in `memory_list`

**File:** `src/jackagent/cli.py:1348-1350`
**Issue:** `MemoryService.list_memories` raises this error only for a blank search query or invalid pagination (`memory.py:516-519`). The command passes `search_query=""` and pre-validates `limit`/`offset` six lines above (`cli.py:1342-1344`), so the handler can never fire.
**Fix:** Remove the handler; keep the pre-validation `typer.Exit(USAGE)` path as the single error surface.

### IN-03: Redaction inconsistency — search output prints raw bank ID

**File:** `src/jackagent/cli.py:658`
**Issue:** The search path echoes `result.bank` verbatim while the non-search path applies `_format_governance_value` (sanitize + redact, line 671). Bank IDs are normally derived, but an explicit `bank` from trusted config flows through here unsanitized, breaking the sanitization pattern used everywhere else in the memory CLI output.
**Fix:** Route line 658 through `_format_governance_value(result.bank)` for consistency.

### IN-04: Deprecated `asyncio.get_event_loop()` in the synchronous governance adapter

**File:** `src/jackagent/core/memory.py:856-862`
**Issue:** `_run_low_level_coroutine` uses `asyncio.get_event_loop()` outside a running loop — deprecated since 3.12 (DeprecationWarning on every `memory delete`), removed in 3.14 (the `RuntimeError` fallback already handles that). If the current loop exists but is closed, `run_until_complete` raises `RuntimeError`, which degrades the delete to `unavailable` instead of failing loudly.
**Fix:** Use `asyncio.new_event_loop()` + `try/finally: loop.close()` unconditionally in this synchronous entry point.

---

_Reviewed: 2026-12-28T17:16:21Z_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
