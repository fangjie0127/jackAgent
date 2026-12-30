<!-- GSD:project-start source:PROJECT.md -->

## Project

**jackAgent**

jackAgent 是一个本地优先的通用 CLI Agent，用于在 coding、办公和通用任务中按用户意图调用工具并完成多步工作。它将 Workspace 边界、审批策略、会话持久化、子 Agent、MCP、可观测性和 Hindsight 长期记忆整合进同一条可恢复的执行链路。

**Core Value:** 在保持用户授权、工作区边界和上下文可信度的前提下，把用户意图转化为可靠、可审计的多步执行结果。

### Constraints

- **安全**: Memory 写入必须默认脱敏，Recall 必须视为不可信上下文，且不能单独授权 write / exec / network 操作。
- **本地优先**: Hindsight 默认本地自托管；服务不可达时记忆功能降级，对话必须继续。
- **架构**: 沿用现有 LangChain / LangGraph / deepagents 核心与 tool registry 边界，不引入平行 Agent 框架。
- **数据最小化**: 长期记忆只保存可跨 Session 复用的原子事实；大段原始对话、工具输出和临时状态不进入默认 Memory。
- **可验证性**: 记忆质量必须在 CLI 应用边界上做行为级验收，而不是只验证 Hindsight API 调用成功。
- **可审计性**: recall、retain、删除、清空等记忆操作必须保留用户可检查的审计记录。

<!-- GSD:project-end -->

<!-- GSD:stack-start source:codebase/STACK.md -->

## Technology Stack

## Languages

- Python >= 3.11 (`.python-version` pins 3.12; `pyproject.toml` sets `requires-python = ">=3.11"`) - all application code in `src/jackagent/`
- TOML - configuration files (loaded via `tomllib` in `src/jackagent/config.py`)
- YAML - CI workflow (`.github/workflows/ci.yml`)

## Runtime

- Python 3.12 (`.python-version`)
- uv (CI uses `astral-sh/setup-uv@v5` in `.github/workflows/ci.yml`)
- Lockfile: `uv.lock` (present, committed)

## Frameworks

- `deepagents` - agent middleware backbone: `FilesystemMiddleware`, `SubAgent`, `SkillsMiddleware` (`src/jackagent/core/agent.py`, `src/jackagent/core/subagents.py`, `src/jackagent/core/skills.py`)
- `langchain-openai` / `langchain-core` - LLM chat model abstraction and tool protocol (`src/jackagent/core/model.py`)
- `mcp` (>= 2.4.1) - MCP client for external tool servers (`src/jackagent/mcp/manager.py`)
- `pydantic` - strict config validation (`src/jackagent/config.py`)
- `typer` + `rich` + `prompt_toolkit` - CLI and REPL UI (`src/jackagent/cli.py`, `src/jackagent/ui/`)
- `pytest` (dev group in `pyproject.toml`)
- `hatchling` build backend (`pyproject.toml [build-system]`)
- `ruff` (lint + format, line-length 100, target py311)
- `mypy` (strict mode)

## Key Dependencies

- `deepagents` - provides the agent loop, filesystem backend, subagent and skill middleware
- `langchain-openai` / `langchain-core` - all model calls route through these (`src/jackagent/core/model.py`)
- `mcp` - stdio and streamable-HTTP MCP tool servers (`src/jackagent/mcp/manager.py`)
- `httpx` (>= 0.27) - web search/fetch and network error classification (`src/jackagent/tools/web.py`, `src/jackagent/core/model.py`)
- `hindsight-client` / `hindsight-langgraph` - long-term memory backend (`src/jackagent/core/memory.py`)
- `langfuse` (optional extra `langfuse`) - observability tracing (`src/jackagent/core/observability.py`)
- `langchain-litellm` (optional extra `litellm`) - LiteLLM model adapter
- `pypdf` (>= 7.4.2) - PDF text extraction for office tools (`src/jackagent/tools/office.py`)

## Configuration

- Model API keys are referenced by env var name only; default `JACKAGENT_API_KEY` (`DEFAULT_MODEL_API_KEY_ENV` in `src/jackagent/config.py`)
- Secrets never enter subprocesses unless whitelisted (`src/jackagent/security/env.py`)
- `pyproject.toml` - single source of project/build/lint/type/test config
- `uv.lock` - locked dependency resolution
- App config is TOML-based via `.jackagent/config.toml` (global + project, trust-gated in `src/jackagent/security/trust.py`); no `.env` file in repo

## Platform Requirements

- Python 3.12 via uv; `uv sync --locked` then `uv run ruff/mypy/pytest` (`.github/workflows/ci.yml`)
- Optional external binary `officecli` on PATH for office tools (`src/jackagent/tools/office.py`)
- CLI application distributed as a Python package (`jackagent = "jackagent.cli:app"` entry point in `pyproject.toml`); no server deployment target

<!-- GSD:stack-end -->

<!-- GSD:conventions-start source:CONVENTIONS.md -->

## Conventions

## Naming Patterns

- Lowercase `snake_case` Python modules, named by domain role: `src/jackagent/core/runner.py`, `src/jackagent/security/policy.py`, `src/jackagent/tools/registry.py`.
- Test files prefixed `test_` and named after the module or behavior they cover: `tests/unit/test_session.py`, `tests/unit/test_shell_security.py`.
- `snake_case` verbs, module-private helpers prefixed with `_` (e.g. `_validate_catalog` in `src/jackagent/tools/registry.py`, `_make_handler` in `tests/unit/test_web_tools.py`).
- Builders/factories use `build_*` or `create_*`: `build_agent` (`src/jackagent/core/agent.py`), `create_web_tools` (`src/jackagent/tools/web.py`).
- Loading from config uses `*_from_config`: `web_settings_from_config` (`src/jackagent/tools/web.py`).
- Module-level constants in `UPPER_SNAKE_CASE` and immutable by default (`DEFAULT_ENABLED_TOOLS` tuple in `src/jackagent/config.py`, `TOOL_CATALOG` tuple in `src/jackagent/tools/registry.py`).
- Use `frozenset`/`tuple` for constant sets: `EXCLUDED_TOOLS` (`src/jackagent/core/agent.py`), `FS_PATH_ARGS` (`src/jackagent/security/paths.py`).
- Domain vocabularies declared as `Literal` type aliases (`ToolName`, `McpRisk`, `ModelAdapter` in `src/jackagent/config.py`).
- Enumerations with stable string values use `enum.StrEnum` (`RiskLevel` in `src/jackagent/tools/registry.py`).
- Immutable value objects use `@dataclass(frozen=True)` (`ModelPreset` in `src/jackagent/config.py`, `ToolMeta`/`ToolEntry` in `src/jackagent/tools/registry.py`).
- Config and validation-bearing models use Pydantic `BaseModel` with `ConfigDict` and validators (`src/jackagent/config.py`).
- Per-module exception hierarchies subclass a module base `Exception` (`ConfigError`/`MissingApiKeyError` in `src/jackagent/config.py`, `ApprovalError`/`ApprovalUnavailableError` in `src/jackagent/security/policy.py`).

## Code Style

- Ruff formatter, configured in `pyproject.toml` (`[tool.ruff]`): `line-length = 100`, `target-version = "py311"`, `quote-style = "double"`.
- Every module starts with `from __future__ import annotations` (all 43 source modules in `src/jackagent/`).
- Ruff rule sets `E, F, I, UP, B, SIM, RUF`; `RUF001-003` ignored because the UI uses Chinese full-width punctuation (`pyproject.toml`).
- `mypy --strict` enforced on both `src` and `tests` (`[tool.mypy]` in `pyproject.toml`); annotate all public functions and use modern PEP 604 unions (`X | None`) and builtin generics.

## Import Organization

- Ruff isort (`I` rules) enforces ordering; absolute imports only — no relative imports observed.
- None; the package lives under `src/` layout (`src/jackagent/`), resolved via `mypy_path = "src"` and hatch packaging config.

## Error Handling

- Define a module-level exception base class and subclass it for specific failures: `SessionError` (`src/jackagent/core/session.py`), `WorkspaceBoundaryError` (`src/jackagent/security/paths.py`), `ModelError` (`src/jackagent/core/model.py`).
- Raise with actionable, user-facing Chinese messages including the offending values (e.g. tool-catalog consistency checks in `src/jackagent/tools/registry.py`, `ApprovalUnavailableError` at `src/jackagent/security/policy.py:416`).
- Validation errors surface as typed exceptions, not bare `ValueError`, so callers can branch precisely.
- UI rendering never raises through the REPL loop; errors are rendered in red via `Console` (`src/jackagent/ui/render.py`).

## Logging

- All user output goes through the renderer abstraction `src/jackagent/ui/render.py` (`print`, `markup=False`, `soft_wrap=True`); never `print()` directly from core/security/tools code.
- Tool descriptions and system prompts use Simplified Chinese (`SYSTEM_PROMPT` in `src/jackagent/core/agent.py`, `TOOL_CATALOG` descriptions in `src/jackagent/tools/registry.py`).

## Comments

- Per project rules (`AGENTS.md`): no documentation/explanatory comments; only occasional "why" comments clarifying design rationale. Code must be self-explanatory.
- Not applicable (Python). Docstrings are sparse; rely on type hints and naming.

## Function Design

## Module Design

- Layered layout with clear dependency direction: `ui` → `core` → `security`/`tools` → `config`; `config.py` is the shared configuration root, `security/` is depended on by core and tools (`src/jackagent/tools/registry.py` imports from `jackagent.security.paths`).
- Subpackages (`core/`, `security/`, `tools/`, `ui/`, `mcp/`, `skills/`) own a single concern each; keep new code in the matching subpackage.
- Minimal `__init__.py` files; re-export sparingly (`src/jackagent/tools/__init__.py`). Import from concrete modules (`jackagent.security.policy`) rather than package roots.

## Architecture Rules (enforced in code)

- **Tool catalog consistency:** tool names exposed by the agent must match `TOOL_CATALOG`; `_validate_catalog` in `src/jackagent/tools/registry.py` fails fast on drift.
- **Workspace boundary:** all filesystem/shell access must route through `WorkspaceBoundary` (`src/jackagent/security/paths.py`).
- **Risk classification:** every tool must declare a `RiskLevel` in `TOOL_CATALOG` (`src/jackagent/tools/registry.py`); approval policy keys off it (`src/jackagent/security/policy.py`).
- **Untrusted content:** web/memory content is reference-only; inject notices like `UNTRUSTED_WEB_NOTICE` (`src/jackagent/tools/web.py`) and mirror the rule in `SYSTEM_PROMPT` (`src/jackagent/core/agent.py`).
- **Linear control flow:** avoid deep nesting per `AGENTS.md`; prefer early returns and helper extraction.

<!-- GSD:conventions-end -->

<!-- GSD:architecture-start source:ARCHITECTURE.md -->

## Architecture

## System Overview

```text

```

## Component Responsibilities

| Component | Responsibility | File |
|-----------|----------------|------|
| CLI 入口 | root callback（带 PROMPT 一次性执行 / 无 PROMPT 进 REPL）、tools/stats/doctor 与 config/sessions/memory 子命令、错误映射到退出码 | `src/jackagent/cli.py` |
| REPL | 交互循环、`/` 命令分发、事件渲染 | `src/jackagent/ui/repl.py` |
| SessionRuntime | 单轮编排：流式执行、HITL 中断恢复、压缩、记忆、trace | `src/jackagent/core/runner.py` |
| AgentGraph | deepagents 图构建、系统提示、中间件注册、harness profile | `src/jackagent/core/agent.py` |
| 模型接入 | LangChain 模型工厂、错误分类、限流重试、连通性探测 | `src/jackagent/core/model.py` |
| 会话持久化 | JSONL 会话记录、会话目录、临时产物 offload | `src/jackagent/core/session.py` |
| 上下文压缩 | 阈值判断、早期对话摘要、工具结果索引/offload | `src/jackagent/core/compaction.py` |
| 长期记忆 | Hindsight client 接入、recall/retain、untrusted 内容标注 | `src/jackagent/core/memory.py` |
| Skills | 内置模式 + `.jackagent/skills` 自定义技能发现与 frontmatter 解析 | `src/jackagent/core/skills.py` |
| 可观测性 | Trace JSONL、Langfuse 上报、成本估算 | `src/jackagent/core/observability.py` |
| 工具目录 | ToolRegistry、ToolMeta/RiskLevel 风险分级、启用开关 | `src/jackagent/tools/registry.py` |
| 审批策略 | 风险×策略矩阵（auto/ask/readonly）、remember 粒度 | `src/jackagent/security/policy.py` |
| 工作区边界 | FS 路径参数校验、workspace 允许目录 | `src/jackagent/security/paths.py` |
| Shell 安全 | shell 命令威胁检测/解析 | `src/jackagent/security/shell.py` |
| 信任体系 | 项目配置信任、`trusted_projects.json`、敏感值 redact | `src/jackagent/security/trust.py`, `src/jackagent/security/redact.py` |
| 环境过滤 | 子进程环境变量脱敏 | `src/jackagent/security/env.py` |
| MCP | 后台 asyncio 线程管理 MCP servers、工具桥接 | `src/jackagent/mcp/manager.py` |

## Pattern Overview

- 框架依赖（deepagents/LangChain/LangGraph）收口在 `core/agent.py`、`core/runner.py`、`core/model.py`、`core/middleware.py`（ADR `docs/adr/0001-deepagents.md`）。
- 安全为横切关注点：所有工具经 `ToolRegistry` 风险分级 + `ApprovalPolicyEngine` 审批 + `WorkspaceBoundary` 路径限制。
- 会话历史以 JSONL 记录流持久化，进程重启后重建。

## Layers

- Purpose: 用户交互、命令解析、输出渲染（text/JSON 双 renderer）
- Location: `src/jackagent/cli.py`, `src/jackagent/ui/`
- Depends on: core 层（SessionRuntime、SessionStore）、security（trust/policy）
- Purpose: 组装 agent 图、驱动单轮流式执行、处理审批中断、压缩与记忆
- Location: `src/jackagent/core/`
- Depends on: tools、security、mcp、config
- Purpose: 实现 fs/shell/web/office/image/memory/ask_user 工具；注册到 `ToolRegistry`
- Location: `src/jackagent/tools/`
- Depends on: security、config；`tools/shell.py` 与 `tools/office.py` 派生子进程
- Purpose: 路径边界、审批矩阵、shell 威胁检测、信任与 redact、环境变量过滤
- Location: `src/jackagent/security/`
- Purpose: 将外部 MCP server 工具桥接为 LangChain `StructuredTool`
- Location: `src/jackagent/mcp/manager.py`

## Data Flow

### Primary Request Path（单轮对话）

### Session 持久化

- 无全局可变单例；`SessionRuntime` 持有会话内状态
- LangGraph 检查点用 `InMemorySaver`（`src/jackagent/core/agent.py`），跨进程恢复靠 JSONL 重建

## Key Abstractions

## Entry Points

- Location: `src/jackagent/cli.py`（`pyproject.toml [project.scripts]`: `jackagent = "jackagent.cli:app"`）
- Triggers: 终端命令 `jackagent ...`
- Responsibilities: root callback（`@app.callback(invoke_without_command=True)`，cli.py:208，`subcommand_metavar="[PROMPT] COMMAND [ARGS]..."`）：带 PROMPT 参数经 `_run_one_shot` 一次性执行后退出（cli.py:325），无 PROMPT 进入 REPL（`run_repl`，cli.py:330，UI 在 `src/jackagent/ui/repl.py`）；选项 `--model --provider --resume --continue --output-format --approval --mode --no-memory --no-trace --trust-project-config --version/-V`；子命令 `tools`（cli.py:521）/`stats`（cli.py:783）/`doctor`（cli.py:1222）与三组子应用 `config`（init/path/show/trust/untrust）、`sessions`（list/show/delete）、`memory`（status/search/list/delete/clear）；MCP 没有子命令，仅是 doctor 的检查项（`_check_mcp`，cli.py:1183）；错误→退出码（`ExitCode`）
- Location: `src/jackagent/__main__.py`

## Architectural Constraints

- **Threading:** 主流程单线程同步；`McpManager` 在专用 daemon 线程运行 asyncio loop（`src/jackagent/mcp/manager.py:143`），主线程经 `run_coroutine_threadsafe` 通信。
- **Python 版本:** `>=3.11`，全模块使用 `from __future__ import annotations`。
- **配置不可放宽:** 项目级配置只能收紧审批策略，放宽需 CLI 参数（`src/jackagent/config.py` 顶部说明）。
- **敏感变量:** 子进程默认不继承名称含 KEY/SECRET/TOKEN/PASSWORD 的环境变量；放行需 `shell_env_passthrough`（项目级禁止设置）。

## Anti-Patterns

### 绕过 ToolRegistry 添加工具

### 在 core 收口文件之外直接调用 deepagents/LangGraph 内部 API

## Error Handling

- 模型错误分类为错误码（auth/rate_limit/context_length/network/...），`src/jackagent/core/model.py` `classify_model_error`
- 限流自动重试（初始 1s，最多 4 次），`src/jackagent/core/model.py`

## Cross-Cutting Concerns

<!-- GSD:architecture-end -->

<!-- GSD:skills-start source:skills/ -->

## Project Skills

| Skill | Description | Path |
|-------|-------------|------|
| verify-jackagent | "驱动 jackAgent 真实 CLI/REPL 并证明行为：一次性对话、REPL 会话、doctor、会话恢复、记忆降级。当需要验证 jackAgent 的用户可见行为（而非 pytest 单元行为）时使用；模型指向本地 mock，无需真实 API key。" | `.claude/skills/verify-jackagent/SKILL.md` |
| verify-shell-gate | "形式化验证 jackAgent 的 run_shell 路径闸门（security/shell.py）：auto 策略下工作区外的删除/写入必须被拦截。改动 security/shell.py、security/policy.py 的审批判定，或 tests/unit/test_shell_security.py 时使用；也用于任何『这命令会不会被误放行/误拦截』的疑问。" | `.claude/skills/verify-shell-gate/SKILL.md` |
<!-- GSD:skills-end -->

<!-- GSD:workflow-start source:GSD defaults -->

## GSD Workflow Enforcement

Before using Edit, Write, or other file-changing tools, start work through a GSD command so planning artifacts and execution context stay in sync.

Use these entry points:
- `$gsd-fast` for a trivial task inline, with no subagents and no PLAN.md
- `$gsd-quick` for small fixes, doc updates, and ad-hoc tasks
- `$gsd-debug` for investigation and bug fixing
- `$gsd-execute-phase` for planned phase work

Do not make direct repo edits outside a GSD workflow unless the user explicitly asks to bypass it.
<!-- GSD:workflow-end -->

<!-- GSD:profile-start -->

## Developer Profile

> Profile not yet configured. Run `$gsd-profile-user` to generate your developer profile.
> This section is managed by `generate-claude-profile` -- do not edit manually.
<!-- GSD:profile-end -->
