---
last_mapped_commit: 9b688556c3466812bb06eeecb0caacb662543cbe
last_mapped_at: 2026-12-27
---
<!-- refreshed: 2026-12-27 -->
# Codebase Concerns

**Analysis Date:** 2026-12-27

## Tech Debt

**Oversized core modules (god-file risk):**
- Issue: `core/runner.py` (~1289 lines), `security/shell.py` (~1232 lines), and `cli.py` (~1039 lines) each concentrate many responsibilities (session orchestration, approval flow, tracing, CLI command surface). Complexity concentrates change risk in a few files.
- Files: `src/jackagent/core/runner.py`, `src/jackagent/security/shell.py`, `src/jackagent/cli.py`
- Impact: Hard to review changes; merge conflicts; unit tests must patch deep internals.
- Fix approach: Extract cohesive units — e.g. approval orchestration out of `runner.py`; tokenizer/threat-analysis split within `shell.py`; CLI subcommands into separate modules.

**Broad `except Exception` handlers:**
- Issue: Many catch-all exception handlers swallow error detail (used for resilience around memory/observability/MCP), e.g. `src/jackagent/core/memory.py:143-244`, `src/jackagent/core/observability.py:326-397`, `src/jackagent/mcp/manager.py:112,200`, `src/jackagent/tools/office.py:722,749`.
- Files: `src/jackagent/core/memory.py`, `src/jackagent/core/observability.py`, `src/jackagent/mcp/manager.py`, `src/jackagent/tools/office.py`, `src/jackagent/core/runner.py`
- Impact: Bugs degrade silently (memory/trace failures invisible to users); harder debugging.
- Fix approach: Narrow exception types or log at debug/warn via the existing trace/observability layer before swallowing.

**Shell threat analysis maintained by hand:**
- Issue: `src/jackagent/security/shell.py` reimplements shell parsing (tokens, redirects, heredocs, wrappers, env prefixes) with hardcoded operator/word tables. New shell syntax or quoting edge cases can bypass classification.
- Files: `src/jackagent/security/shell.py`, `src/jackagent/security/policy.py`
- Impact: Approval policy for shell commands depends on this custom parser; a parsing gap could misclassify a dangerous command as safe.
- Fix approach: Keep adversarial test coverage growing (`tests/unit/test_shell_security.py`); consider falling back to "always ask" for commands the parser cannot fully tokenize (`shell_tokens` returning `None` path) and document that invariant.

## Known Bugs

- Not detected in static review. The open backlog in `.tickets/` (e.g. `.tickets/18-fix-config-wiring-and-doc-gaps.md`, `.tickets/06-run-shell-truncation.md`) tracks suspected issues; consult it before planning fixes.

## Security Considerations

**Shell execution surface:**
- Risk: Agent-executed shell commands can exceed the workspace unless policy/approval gates work correctly.
- Files: `src/jackagent/tools/shell.py`, `src/jackagent/security/shell.py`, `src/jackagent/security/policy.py`
- Current mitigation: `shell_threat()` classification, dangerous-command rules (`match_dangerous_command` in `policy.py`), approval policy (HITL), env filtering via `src/jackagent/security/env.py` (`filter_subprocess_env`).
- Recommendations: Treat parser classification as a supplement, not the sole gate; keep approval as default for unpinned/unknown programs.

**Workspace boundary:**
- Risk: File tools escaping the workspace (symlinks, path traversal).
- Files: `src/jackagent/security/paths.py`, `src/jackagent/tools/registry.py`
- Current mitigation: `WorkspaceBoundary` resolves roots and enforces via `FilesystemPermission` (deepagents middleware); covered by `tests/unit/test_fs_tools.py`, `tests/unit/test_workspace_boundary.py`.
- Recommendations: Add explicit symlink-escape tests if not already covered.

**Subprocess env leakage:**
- Risk: API keys passed to child processes (officecli, shell).
- Files: `src/jackagent/tools/office.py:110-112`, `src/jackagent/tools/shell.py:70`
- Current mitigation: `filter_subprocess_env` with configurable `env_passthrough`; tested in `tests/unit/test_env_filter.py`.
- Recommendations: Default-deny passthrough for `*_KEY`/`*_TOKEN` names.

**Config trust:**
- Risk: Malicious project-level `.jackagent/config.toml` auto-executing settings.
- Files: `src/jackagent/config.py`, `src/jackagent/security/trust.py`
- Current mitigation: Project config requires explicit trust confirmation (`test_config_trust.py`, `test_trust_ui.py`).

**Secrets handling:**
- API keys are referenced by env var name only (`JACKAGENT_API_KEY`, `TAVILY_API_KEY`, `HINDSIGHT_API_KEY`, Langfuse keys) — see `src/jackagent/config.py:63,354,373` and `src/jackagent/core/observability.py:23-24`. No plaintext key storage detected. No `.env` file is committed (not in repo listing).

## Performance Bottlenecks

**Office tool subprocess timeouts:**
- Problem: Office operations shell out to `officecli` synchronously (`subprocess.run`) with timeouts (`src/jackagent/tools/office.py:112,504`); large documents block the event flow.
- Files: `src/jackagent/tools/office.py`
- Cause: Synchronous subprocess in the agent loop.
- Improvement path: Streaming progress events or async execution with cancellation.

**Unbounded session archive growth:**
- Problem: Session/tool-result records accumulate on disk (`src/jackagent/core/session.py`, `save_tool_result_archive`); no retention policy detected.
- Files: `src/jackagent/core/session.py`
- Improvement path: Add pruning/rotation for old sessions and large tool-result archives.

## Fragile Areas

**Runner orchestration:**
- Files: `src/jackagent/core/runner.py`
- Why fragile: Central pipeline ties model, MCP, skills, memory, approvals, tracing, and compaction together; changes ripple widely.
- Safe modification: Change one concern per edit; rely on `tests/unit/test_runner.py`, `test_approval_flow.py`, `test_coding_loop.py`.

**Tool registry invariants:**
- Files: `src/jackagent/tools/registry.py`
- Why fragile: Hardcoded tool-name sets (e.g. `TODO_TOOL_NAMES`, FS path-arg maps in `src/jackagent/security/paths.py:FS_PATH_ARGS`) must stay in sync with deepagents middleware expectations; mismatch raises at runtime.
- Safe modification: Update sets and their tests (`tests/unit/test_registry.py`) together.

**Shell policy parser:**
- Files: `src/jackagent/security/shell.py`
- Why fragile: Hand-rolled parser; every new operator/quoting form is a potential bypass (see Tech Debt).
- Safe modification: Add a failing security test first, then extend tables; never "loosen" classification without a test proving safety.
- Test coverage: `tests/unit/test_shell_security.py` exists; gaps should target process substitution and heredoc edge cases.

## Scaling Limits

**Single-process CLI architecture:**
- Current capacity: One interactive session per process; MCP servers spawned per-session (`src/jackagent/mcp/manager.py`).
- Limit: No multi-session concurrency or remote multi-tenant use; long sessions bounded by context compaction (`src/jackagent/core/compaction.py`).
- Scaling path: Not a current goal; if needed, externalize session store and run MCP servers as shared services.

## Dependencies at Risk

**`deepagents` (unpinned):**
- Risk: Core filesystem middleware and agent loop come from `deepagents` with no version constraint in `pyproject.toml`; upstream API changes break the app silently at next sync.
- Files: `pyproject.toml`, `src/jackagent/security/paths.py` (imports `deepagents.middleware.filesystem`)
- Impact: Build/runtime breakage; security-relevant middleware behavior may change.
- Migration plan: Pin a lower bound (and prefer exact range) in `pyproject.toml`; keep lockfile (`uv.lock`) in sync.

**`officecli` external binary:**
- Risk: Optional external tool (`>=1.0.137` per `README.md`); version drift changes behavior of all office tools.
- Files: `src/jackagent/tools/office.py`, `README.md`
- Migration plan: Version detection in `doctor` exists; add minimum-version enforcement before tool registration.

**Provider SDK surface (`langchain-openai`, optional `langchain-litellm`, `langfuse`):**
- Risk: Fast-moving LangChain ecosystem; optional extras unpinned.
- Files: `pyproject.toml`, `src/jackagent/core/model.py`, `src/jackagent/core/observability.py`
- Migration plan: Keep adapter logic isolated in `core/model.py` / `core/observability.py`; pin extras when adopted.

## Missing Critical Features

**No CI pipeline config detected:**
- Problem: `.github/` exists but no workflow for lint/type/test gates was found in the listing.
- Blocks: Automated enforcement of `ruff` + strict `mypy` + `pytest` defined in `pyproject.toml`.

**No published versioning/release automation:**
- Problem: Version derived from `src/jackagent/__init__.py` via hatch; no tag/release tooling detected.
- Blocks: Reproducible releases for `uv tool install .` users.

## Test Coverage Gaps

**Office tools edge paths:**
- What's not tested: Error branches around `officecli` absence/malformed output beyond e2e happy paths.
- Files: `src/jackagent/tools/office.py`, `tests/unit/test_office_tools.py`, `tests/unit/test_office_e2e.py`
- Risk: Silent tool failures degrade office workflows.
- Priority: Medium

**Shell security adversarial cases:**
- What's not tested: Exhaustive parser edge cases (nested process substitution, exotic quoting, wrapper-option variants).
- Files: `src/jackagent/security/shell.py`, `tests/unit/test_shell_security.py`
- Risk: Policy bypass for dangerous commands.
- Priority: High

**Runner failure paths:**
- What's not tested: Model/network failure mid-loop with memory + trace active (broad `except Exception` blocks in `src/jackagent/core/memory.py`, `src/jackagent/core/observability.py` may mask regressions).
- Files: `src/jackagent/core/runner.py`, `tests/unit/test_runner.py`
- Risk: Silent data loss in memory/session persistence.
- Priority: High

**MCP lifecycle:**
- What's not tested: Server crash/reconnect behavior mid-session.
- Files: `src/jackagent/mcp/manager.py`, `tests/unit/test_mcp_manager.py`, `tests/unit/test_mcp_runtime.py`
- Risk: Hung sessions or lost tools without user feedback.
- Priority: Medium

**Overall:** Coverage is broad (49 unit test modules under `tests/unit/`, ~20k test lines total per `wc -l`) — gaps are edge/failure paths rather than missing suites.

---

*Concerns audit: 2026-12-27*
