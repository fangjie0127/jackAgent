---
last_mapped_commit: 9b688556c3466812bb06eeecb0caacb662543cbe
last_mapped_at: 2026-12-27
---
# Coding Conventions

**Analysis Date:** 2026-12-27

## Naming Patterns

**Files:**
- Lowercase `snake_case` Python modules, named by domain role: `src/jackagent/core/runner.py`, `src/jackagent/security/policy.py`, `src/jackagent/tools/registry.py`.
- Test files prefixed `test_` and named after the module or behavior they cover: `tests/unit/test_session.py`, `tests/unit/test_shell_security.py`.

**Functions:**
- `snake_case` verbs, module-private helpers prefixed with `_` (e.g. `_validate_catalog` in `src/jackagent/tools/registry.py`, `_make_handler` in `tests/unit/test_web_tools.py`).
- Builders/factories use `build_*` or `create_*`: `build_agent` (`src/jackagent/core/agent.py`), `create_web_tools` (`src/jackagent/tools/web.py`).
- Loading from config uses `*_from_config`: `web_settings_from_config` (`src/jackagent/tools/web.py`).

**Variables:**
- Module-level constants in `UPPER_SNAKE_CASE` and immutable by default (`DEFAULT_ENABLED_TOOLS` tuple in `src/jackagent/config.py`, `TOOL_CATALOG` tuple in `src/jackagent/tools/registry.py`).
- Use `frozenset`/`tuple` for constant sets: `EXCLUDED_TOOLS` (`src/jackagent/core/agent.py`), `FS_PATH_ARGS` (`src/jackagent/security/paths.py`).

**Types:**
- Domain vocabularies declared as `Literal` type aliases (`ToolName`, `McpRisk`, `ModelAdapter` in `src/jackagent/config.py`).
- Enumerations with stable string values use `enum.StrEnum` (`RiskLevel` in `src/jackagent/tools/registry.py`).
- Immutable value objects use `@dataclass(frozen=True)` (`ModelPreset` in `src/jackagent/config.py`, `ToolMeta`/`ToolEntry` in `src/jackagent/tools/registry.py`).
- Config and validation-bearing models use Pydantic `BaseModel` with `ConfigDict` and validators (`src/jackagent/config.py`).
- Per-module exception hierarchies subclass a module base `Exception` (`ConfigError`/`MissingApiKeyError` in `src/jackagent/config.py`, `ApprovalError`/`ApprovalUnavailableError` in `src/jackagent/security/policy.py`).

## Code Style

**Formatting:**
- Ruff formatter, configured in `pyproject.toml` (`[tool.ruff]`): `line-length = 100`, `target-version = "py311"`, `quote-style = "double"`.
- Every module starts with `from __future__ import annotations` (all 43 source modules in `src/jackagent/`).

**Linting:**
- Ruff rule sets `E, F, I, UP, B, SIM, RUF`; `RUF001-003` ignored because the UI uses Chinese full-width punctuation (`pyproject.toml`).
- `mypy --strict` enforced on both `src` and `tests` (`[tool.mypy]` in `pyproject.toml`); annotate all public functions and use modern PEP 604 unions (`X | None`) and builtin generics.

## Import Organization

**Order:**
1. `from __future__ import annotations`
2. Standard library (`os`, `re`, `tomllib`, `pathlib`, `collections.abc`, `typing`)
3. Third-party (`pydantic`, `langchain_core`, `deepagents`, `httpx`)
4. First-party `jackagent.*` imports, grouped by subpackage

- Ruff isort (`I` rules) enforces ordering; absolute imports only — no relative imports observed.

**Path Aliases:**
- None; the package lives under `src/` layout (`src/jackagent/`), resolved via `mypy_path = "src"` and hatch packaging config.

## Error Handling

**Patterns:**
- Define a module-level exception base class and subclass it for specific failures: `SessionError` (`src/jackagent/core/session.py`), `WorkspaceBoundaryError` (`src/jackagent/security/paths.py`), `ModelError` (`src/jackagent/core/model.py`).
- Raise with actionable, user-facing Chinese messages including the offending values (e.g. tool-catalog consistency checks in `src/jackagent/tools/registry.py`, `ApprovalUnavailableError` at `src/jackagent/security/policy.py:416`).
- Validation errors surface as typed exceptions, not bare `ValueError`, so callers can branch precisely.
- UI rendering never raises through the REPL loop; errors are rendered in red via `Console` (`src/jackagent/ui/render.py`).

## Logging

**Framework:** No logging framework; output is presentation-only through Rich `Console`.

**Patterns:**
- All user output goes through the renderer abstraction `src/jackagent/ui/render.py` (`print`, `markup=False`, `soft_wrap=True`); never `print()` directly from core/security/tools code.
- Tool descriptions and system prompts use Simplified Chinese (`SYSTEM_PROMPT` in `src/jackagent/core/agent.py`, `TOOL_CATALOG` descriptions in `src/jackagent/tools/registry.py`).

## Comments

**When to Comment:**
- Per project rules (`AGENTS.md`): no documentation/explanatory comments; only occasional "why" comments clarifying design rationale. Code must be self-explanatory.

**JSDoc/TSDoc:**
- Not applicable (Python). Docstrings are sparse; rely on type hints and naming.

## Function Design

**Size:** Most functions are small and single-purpose; a few orchestration modules are large (`src/jackagent/core/runner.py` ~1289 lines, `src/jackagent/cli.py` ~1039 lines) — prefer extracting helpers when touching them.

**Parameters:** Explicit keyword arguments for anything beyond 2–3 simple values (see `build_agent` signature in `src/jackagent/core/agent.py`); keyword-only flags after `*`. Defaults only on external/user-facing interfaces per `AGENTS.md`.

**Return Values:** Return domain dataclasses/Pydantic models rather than dicts where possible (`ToolMeta`, `Session.records`); `-> None` annotated explicitly for procedures.

## Module Design

**Exports:**
- Layered layout with clear dependency direction: `ui` → `core` → `security`/`tools` → `config`; `config.py` is the shared configuration root, `security/` is depended on by core and tools (`src/jackagent/tools/registry.py` imports from `jackagent.security.paths`).
- Subpackages (`core/`, `security/`, `tools/`, `ui/`, `mcp/`, `skills/`) own a single concern each; keep new code in the matching subpackage.

**Barrel Files:**
- Minimal `__init__.py` files; re-export sparingly (`src/jackagent/tools/__init__.py`). Import from concrete modules (`jackagent.security.policy`) rather than package roots.

## Architecture Rules (enforced in code)

- **Tool catalog consistency:** tool names exposed by the agent must match `TOOL_CATALOG`; `_validate_catalog` in `src/jackagent/tools/registry.py` fails fast on drift.
- **Workspace boundary:** all filesystem/shell access must route through `WorkspaceBoundary` (`src/jackagent/security/paths.py`).
- **Risk classification:** every tool must declare a `RiskLevel` in `TOOL_CATALOG` (`src/jackagent/tools/registry.py`); approval policy keys off it (`src/jackagent/security/policy.py`).
- **Untrusted content:** web/memory content is reference-only; inject notices like `UNTRUSTED_WEB_NOTICE` (`src/jackagent/tools/web.py`) and mirror the rule in `SYSTEM_PROMPT` (`src/jackagent/core/agent.py`).
- **Linear control flow:** avoid deep nesting per `AGENTS.md`; prefer early returns and helper extraction.

---

*Convention analysis: 2026-12-27*
