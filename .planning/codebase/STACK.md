---
last_mapped_commit: 9b688556c3466812bb06eeecb0caacb662543cbe
last_mapped_at: 2026-12-27
---
# Technology Stack

**Analysis Date:** 2026-12-27

## Languages

**Primary:**
- Python >= 3.11 (`.python-version` pins 3.12; `pyproject.toml` sets `requires-python = ">=3.11"`) - all application code in `src/jackagent/`

**Secondary:**
- TOML - configuration files (loaded via `tomllib` in `src/jackagent/config.py`)
- YAML - CI workflow (`.github/workflows/ci.yml`)

## Runtime

**Environment:**
- Python 3.12 (`.python-version`)

**Package Manager:**
- uv (CI uses `astral-sh/setup-uv@v5` in `.github/workflows/ci.yml`)
- Lockfile: `uv.lock` (present, committed)

## Frameworks

**Core:**
- `deepagents` - agent middleware backbone: `FilesystemMiddleware`, `SubAgent`, `SkillsMiddleware` (`src/jackagent/core/agent.py`, `src/jackagent/core/subagents.py`, `src/jackagent/core/skills.py`)
- `langchain-openai` / `langchain-core` - LLM chat model abstraction and tool protocol (`src/jackagent/core/model.py`)
- `mcp` (>= 2.4.1) - MCP client for external tool servers (`src/jackagent/mcp/manager.py`)
- `pydantic` - strict config validation (`src/jackagent/config.py`)
- `typer` + `rich` + `prompt_toolkit` - CLI and REPL UI (`src/jackagent/cli.py`, `src/jackagent/ui/`)

**Testing:**
- `pytest` (dev group in `pyproject.toml`)

**Build/Dev:**
- `hatchling` build backend (`pyproject.toml [build-system]`)
- `ruff` (lint + format, line-length 100, target py311)
- `mypy` (strict mode)

## Key Dependencies

**Critical:**
- `deepagents` - provides the agent loop, filesystem backend, subagent and skill middleware
- `langchain-openai` / `langchain-core` - all model calls route through these (`src/jackagent/core/model.py`)
- `mcp` - stdio and streamable-HTTP MCP tool servers (`src/jackagent/mcp/manager.py`)
- `httpx` (>= 0.27) - web search/fetch and network error classification (`src/jackagent/tools/web.py`, `src/jackagent/core/model.py`)

**Infrastructure:**
- `hindsight-client` / `hindsight-langgraph` - long-term memory backend (`src/jackagent/core/memory.py`)
- `langfuse` (optional extra `langfuse`) - observability tracing (`src/jackagent/core/observability.py`)
- `langchain-litellm` (optional extra `litellm`) - LiteLLM model adapter
- `pypdf` (>= 7.4.2) - PDF text extraction for office tools (`src/jackagent/tools/office.py`)

## Configuration

**Environment:**
- Model API keys are referenced by env var name only; default `JACKAGENT_API_KEY` (`DEFAULT_MODEL_API_KEY_ENV` in `src/jackagent/config.py`)
- Secrets never enter subprocesses unless whitelisted (`src/jackagent/security/env.py`)

**Build:**
- `pyproject.toml` - single source of project/build/lint/type/test config
- `uv.lock` - locked dependency resolution
- App config is TOML-based via `.jackagent/config.toml` (global + project, trust-gated in `src/jackagent/security/trust.py`); no `.env` file in repo

## Platform Requirements

**Development:**
- Python 3.12 via uv; `uv sync --locked` then `uv run ruff/mypy/pytest` (`.github/workflows/ci.yml`)
- Optional external binary `officecli` on PATH for office tools (`src/jackagent/tools/office.py`)

**Production:**
- CLI application distributed as a Python package (`jackagent = "jackagent.cli:app"` entry point in `pyproject.toml`); no server deployment target

---

*Stack analysis: 2026-12-27*
