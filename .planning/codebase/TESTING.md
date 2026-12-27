---
last_mapped_commit: 9b688556c3466812bb06eeecb0caacb662543cbe
last_mapped_at: 2026-12-27
---
# Testing Patterns

**Analysis Date:** 2026-12-27

## Test Framework

**Runner:**
- pytest (dev dependency group in `pyproject.toml`)
- Config: `[tool.pytest.ini_options]` in `pyproject.toml` — `testpaths = ["tests"]`, `norecursedirs = [".*", "fixtures"]`

**Assertion Library:**
- Plain `assert` statements (pytest style); no separate assertion library.

**Run Commands:**
```bash
uv run pytest             # Run all tests
uv run pytest -k session  # Filter by keyword
uv run pytest --cov       # Coverage (add pytest-cov first; not currently configured)
uv run ruff check && uv run mypy   # Lint + strict typecheck gate over src and tests
```

## Test File Organization

**Location:**
- Centralized under `tests/`, not co-located: `tests/unit/test_<module>.py` mirrors `src/jackagent/<module>.py`.
- Shared fixtures in `tests/conftest.py`; shared test doubles in `tests/unit/fakes.py`.
- Static test assets in `tests/fixtures/` (`tests/fixtures/mcp_echo_server.py`, `tests/fixtures/sample_repo/`), excluded from mypy.

**Naming:**
- `test_<area>.py` files; plain `test_<behavior>` functions; private helpers prefixed `_` (e.g. `_make_handler` in `tests/unit/test_web_tools.py`).

**Structure:**
```
tests/
├── conftest.py           # autouse env/home isolation fixtures
├── fixtures/             # static assets, fake MCP server
└── unit/
    ├── fakes.py          # shared in-memory fakes (FakeHindsightClient, ScriptedChatModel)
    └── test_*.py         # one file per source module/concern
```

## Test Structure

**Suite Organization:**
```python
# tests/unit/test_session.py
def test_session_create_writes_meta_first_line(home_dir: Path, workdir: Path) -> None:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="deepseek-chat")
    assert SESSION_ID_PATTERN.match(session.meta.id)
    lines = session.path.read_text(encoding="utf-8").splitlines()
    assert meta["type"] == "session_meta"
```

**Patterns:**
- Arrange–act–assert in a single function; no `Given/When/Then` comments.
- Integration-style tests run real components against `tmp_path` and local servers rather than broad mocks (e.g. `ThreadingHTTPServer` in `tests/unit/test_web_tools.py`, echo MCP server in `tests/fixtures/mcp_echo_server.py` used by `tests/unit/test_mcp_manager.py`).
- Deterministic time/filesystem via `tmp_path` and `monkeypatch`; session IDs/timestamps asserted by pattern (`SESSION_ID_PATTERN`, `datetime.fromisoformat(...)`) not exact values.

## Mocking

**Framework:** `pytest.MonkeyPatch` + hand-written fakes; no `unittest.mock`/`respx` usage.

**Patterns:**
```python
# tests/conftest.py — autouse environment isolation
@pytest.fixture(autouse=True)
def home_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"; home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("JACKAGENT_API_KEY", raising=False)
    return home

# tests/unit/fakes.py — recording fake with injectable failure
class FakeHindsightClient:
    def recall(self, *, bank_id, query, budget, max_tokens) -> Any:
        self.recall_calls.append({...})
        if self.fail_recall is not None:
            raise self.fail_recall
```

**What to Mock:**
- External SDKs and I/O boundaries: hindsight client, OpenAI-compatible chat models (`ScriptedChatModel` in `tests/unit/fakes.py` subclassing `BaseChatModel`), OfficeCLI detection (`monkeypatch.setattr(office_module, "detect_officecli", ...)` in `tests/conftest.py`), HTTP via local `ThreadingHTTPServer`.
- Environment variables and `HOME` (autouse in `tests/conftest.py`).

**What NOT to Mock:**
- Domain logic: session store, policy engine, trust store, registry — tested against real implementations on `tmp_path`.
- Config loading: `tests/unit/test_config.py` builds real `Config`/`ModelConfig` objects.

## Fixtures and Factories

**Test Data:**
```python
# tests/unit/test_web_tools.py
SESSION_ID = "20260101-000000-abcdef"
PAGE_HTML = ("<!doctype html>...")  # module-level constants for shared payloads
```
- Inline construction of domain objects (`SessionStore().create(...)`, `ApprovalRequest(...)`); no factory library.

**Location:**
- Shared fixtures: `tests/conftest.py` (`home_dir`, `officecli_unavailable`, `workdir`).
- Shared fakes: `tests/unit/fakes.py`.
- Static assets: `tests/fixtures/`.

## Coverage

**Requirements:** None enforced (no coverage plugin configured in `pyproject.toml`).

**View Coverage:**
```bash
uv run pytest --cov=jackagent --cov-report=term-missing   # requires adding pytest-cov
```

## Test Types

**Unit Tests:**
- All suites live in `tests/unit/` despite some being integration-flavored; they exercise single modules with real filesystem (`tmp_path`) and in-process servers (40+ files; largest: `tests/unit/test_cli.py` at 1,766 lines).

**Integration Tests:**
- Embedded in unit files: CLI flows (`tests/unit/test_cli.py` via Typer's CLI runner), MCP lifecycle (`tests/unit/test_mcp_manager.py` + `tests/fixtures/mcp_echo_server.py`), HTTP tools (`tests/unit/test_web_tools.py`), Office tools (`tests/unit/test_office_tools.py`, `test_office_e2e.py` with OfficeCLI mocked unavailable by default).

**E2E Tests:**
- Not present as a separate suite; closest is `tests/unit/test_office_e2e.py` and `tests/unit/test_coding_loop.py` (agent loop with `ScriptedChatModel`).

## Common Patterns

**Async Testing:**
- Synchronous test functions throughout; async boundaries are driven through the agent runner or tool `.invoke()` APIs instead of `pytest-asyncio`.

**Error Testing:**
```python
with pytest.raises(SessionError):
    store.load("missing-id")
```
- ~80 `pytest.raises` assertions across `tests/unit/`, always asserting the module-specific error type (e.g. `ConfigError`, `WorkspaceBoundaryError`).

**Security Testing:**
- Dedicated suites assert boundary and redaction behavior: `tests/unit/test_shell_security.py`, `tests/unit/test_workspace_boundary.py`, `tests/unit/test_policy.py`, `tests/unit/test_redact.py`, `tests/unit/test_env_filter.py`. New security-relevant code must extend these patterns.

**CLI Testing:**
- Use Typer's test runner against `jackagent.cli:app` (`tests/unit/test_cli.py`, `test_cli_trust.py`, `test_cli_approval.py`), asserting exit codes and Rich-rendered stdout text.

---

*Testing analysis: 2026-12-27*
