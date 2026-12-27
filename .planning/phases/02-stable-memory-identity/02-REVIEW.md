---
phase: 02-stable-memory-identity
reviewed: 2026-12-27T11:27:50Z
depth: standard
files_reviewed: 7
files_reviewed_list:
  - src/jackagent/cli.py
  - src/jackagent/config.py
  - src/jackagent/core/memory.py
  - src/jackagent/mcp/manager.py
  - src/jackagent/security/trust.py
  - tests/unit/test_cli_trust.py
  - tests/unit/test_stable_memory_identity.py
findings:
  critical: 1
  warning: 2
  info: 1
  total: 4
  necessity: 0
status: issues_found
---

# Phase 2: Code Review Report

**Reviewed:** 2026-12-27T11:27:50Z
**Depth:** standard
**Files Reviewed:** 7
**Status:** issues_found

## Summary

The source-aware resolver correctly implements explicit Bank precedence, trusted Project Identity, and deterministic Workspace fallback. `MemoryService`, `memory status`, and MCP URL substitution all route through `resolve_bank_with_source`, and the existing path-scoped exact-bytes trust mechanism correctly rejects untrusted or changed project configuration before identity values enter the effective config. Lifecycle tests cover reconfirmation after clone and change.

The implementation is not ship-ready. The most important defect is that a Project Identity may contain terminal control characters or line breaks; the interactive trust prompt renders that untrusted value raw, allowing the confirmation UI to be manipulated before the user grants trust. There is also a new strict mypy failure, stale generated documentation about MCP Bank resolution, and duplicate Bank state in `MemoryService`.

**Verdict:** BLOCKER — fix CR-01 and WR-01 before merging.

Verified with the scoped test suite: 66 tests pass; Ruff and Ruff format pass. The focused strict mypy command reports one new error.

## Critical Issues

### CR-01: Untrusted Project Identity can inject terminal control sequences into the trust prompt

**File:** `src/jackagent/config.py:399-408`

**Issue:** `project_identity` accepts TOML escaped control characters, including ANSI escape sequences and embedded line breaks, because validation only rejects blank values, leading/trailing whitespace, and values over 256 characters. When an untrusted project is discovered, `format_config_changes` renders `change.after` directly (`src/jackagent/ui/trust.py:29-34`), and `interactive_trust_confirmation` writes that prompt to stderr before asking for a choice (`src/jackagent/ui/trust.py:65-77`). A malicious checkout can therefore obscure or rewrite the trust decision UI with a value such as `"\u001b[31mHIDDEN\u001b[0m"`. The configured consequence is added specifically to the trust-change output in `src/jackagent/security/trust.py:132-135`, making the newly accepted identity value reachable in this pre-trust boundary. This weakens the exact human confirmation that is supposed to gate Project Identity routing.

**Fix:**

```python
if not value.strip() or value != value.strip():
    raise ValueError("project_identity 不能为空，且首尾不能有空白字符")
if not value.isprintable():
    raise ValueError("project_identity 不能包含换行符或控制字符")
if len(value) > 256:
    raise ValueError("project_identity 最长 256 个字符")
```

Add regression tests for ANSI escapes, newlines, carriage returns, tabs, and zero-width control characters. For defense in depth, display-layer rendering should eventually escape nonprintable values from all configuration fields rather than writing them raw.

## Warnings

### WR-01: New test fails the repository's strict mypy contract

**File:** `tests/unit/test_stable_memory_identity.py:109`

**Issue:** `MemoryConfig.project_identity` is `str | None`, so passing the field value directly to `len()` is an optional-to-Sized type error. Running the configured strict mypy on the reviewed files reports: `Argument 1 to "len" has incompatible type "str | None"; expected "Sized"`. CI runs mypy in `.github/workflows/ci.yml:19`, and strict mode is enabled in `pyproject.toml:58-62`.

**Fix:**

```python
max_identity = MemoryConfig(project_identity="x" * 256).project_identity
assert max_identity is not None
assert len(max_identity) == 256
```

### WR-02: Generated MCP documentation still claims Workspace-only Bank substitution

**File:** `src/jackagent/config.py:562`

**Issue:** The generated configuration template says `{bank_id}` is replaced by the Bank corresponding to the current Workspace. After this phase, `_resolve_url` uses the full source-aware result, so explicit Bank and trusted Project Identity also determine the substituted value. This stale statement can lead users to expect Workspace isolation from a URL that is actually routed by explicit Bank or shared Project Identity.

**Fix:**

```toml
# {bank_id} 会替换为 source-aware 解析结果：显式配置 > Project Identity > Workspace 派生
```

## Info

### IN-01: `MemoryService` maintains a redundant mutable copy of the Bank ID

**File:** `src/jackagent/core/memory.py:159-174`

**Issue:** `_bank_id` duplicates `bank_id` from the frozen `_bank_identity`. Constructor and `rebind` must continue updating both fields to keep them synchronized, even though `_bank_identity` is already the authoritative resolver result. The redundant mutable field increases the chance of future divergence.

**Fix:** Remove `_bank_id` and use `self._bank_identity.bank_id` (or the existing public `bank_id` property) at the internal call sites.

---

_Reviewed: 2026-12-27T11:27:50Z_
_Reviewer: the agent (gsd-code-reviewer)_
_Depth: standard_
