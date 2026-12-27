---
last_mapped_commit: 9b688556c3466812bb06eeecb0caacb662543cbe
last_mapped_at: 2026-12-27
---
# External Integrations

**Analysis Date:** 2026-12-27

## APIs & External Services

**LLM Providers** (presets in `BUILTIN_MODEL_PRESETS`, `src/jackagent/config.py`; adapter dispatch in `src/jackagent/core/model.py`):
- DeepSeek - OpenAI-compatible adapter, base URL `https://api.deepseek.com` (default provider)
- OpenAI - `https://api.openai.com/v1`
- Anthropic - adapter `anthropic` (no preset base URL)
- Google Gemini - adapter `gemini`
- Qwen (DashScope) - `https://dashscope.aliyuncs.com/compatible-mode/v1`
- OpenRouter - `https://openrouter.ai/api/v1`
- Ollama (local) - `http://localhost:11434/v1`, no API key required
- LiteLLM - optional `litellm` extra, arbitrary provider routing
  - Auth: env var named by `model.api_key_env`, default `JACKAGENT_API_KEY` (`src/jackagent/config.py`)

**Web Search / Fetch** (`src/jackagent/tools/web.py`):
- Tavily - `web_search` tool, default base `https://api.tavily.com`
  - Auth: `TAVILY_API_KEY` (configurable via `web.api_key_env` in `src/jackagent/config.py`)
- SearXNG - self-hosted instance, requires `web.base_url`
- Plain HTTP fetch - `web_fetch` tool via `httpx` with 2 MB download cap and untrusted-content notice

**Office Documents** (`src/jackagent/tools/office.py`):
- External CLI `officecli` (looked up via `shutil.which`) invoked as subprocess; PDF read-only fallback via `pypdf`

## Data Storage

**Databases:**
- None directly; long-term memory is delegated to Hindsight

**Memory / Vector Store:**
- Hindsight - provider `hindsight`, default `http://localhost:8888` (`MemoryConfig` in `src/jackagent/config.py`, client in `src/jackagent/core/memory.py`)
  - Client: `hindsight-client` / `hindsight-langgraph`
  - Auth: `HINDSIGHT_API_KEY` (configurable `memory.api_key_env`)

**File Storage:**
- Local filesystem only: sessions and traces under `~/.jackagent/` (traces default `~/.jackagent/traces`, `src/jackagent/core/observability.py`); workspace boundary enforced by `src/jackagent/security/paths.py`

**Caching:**
- None

## Authentication & Identity

**Auth Provider:**
- None (local CLI). API keys only, always sourced from environment variables selected by config, never hardcoded (`src/jackagent/config.py`, `src/jackagent/security/env.py`)

## Monitoring & Observability

**Error Tracking:**
- None

**Tracing:**
- Local JSONL traces - default provider `local`, one file per session in `~/.jackagent/traces` (`TraceRecorder` in `src/jackagent/core/observability.py`)
- Langfuse - optional provider `langfuse` (extra `langfuse`), env vars `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` (`src/jackagent/core/observability.py`)
- Secret redaction applied by default (`src/jackagent/security/redact.py`, `observability.redact` config)

**Logs:**
- Warnings to stderr; JSONL trace files; no structured logger

## CI/CD & Deployment

**Hosting:**
- None (local CLI tool)

**CI Pipeline:**
- GitHub Actions - ruff check + format check, strict mypy, pytest on Python 3.12 (`.github/workflows/ci.yml`)

## MCP Tool Servers

**Incoming:** None

**Outgoing** (`src/jackagent/mcp/manager.py`, `McpServerConfig` in `src/jackagent/config.py`):
- stdio transport - spawn local server process with filtered env (`${VAR}` interpolation from environment)
- `streamable_http` transport - HTTP MCP servers with custom headers
- Tools are namespaced, risk-classified (`readonly`/`write`/`exec`/`network`), and gated by `src/jackagent/security/policy.py`

## Environment Configuration

**Required env vars:**
- `JACKAGENT_API_KEY` (default model key env; per-profile override via `model.api_key_env`)
- `TAVILY_API_KEY` (when `web.search_provider = "tavily"`)
- `HINDSIGHT_API_KEY` (when memory backend requires auth)
- `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_BASE_URL` (when `observability.provider = "langfuse"`)

**Secrets location:**
- Environment variables only; subprocess/MCP env filtered by `src/jackagent/security/env.py` (variables containing KEY/SECRET/TOKEN/PASSWORD are stripped unless whitelisted)

## Webhooks & Callbacks

**Incoming:** None

**Outgoing:** None (all outbound calls are request/response via `httpx` or MCP clients)

---

*Integration audit: 2026-12-27*
