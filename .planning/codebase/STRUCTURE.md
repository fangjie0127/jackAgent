---
last_mapped_commit: 9b688556c3466812bb06eeecb0caacb662543cbe
last_mapped_at: 2026-12-27
---
# Codebase Structure

**Analysis Date:** 2026-12-27

## Directory Layout

```
jackAgent/
├── src/jackagent/        # 主包（hatchling，src layout）
│   ├── cli.py            # Typer CLI 入口与子命令
│   ├── config.py         # Pydantic 分层配置（global + project + trust）
│   ├── core/             # Agent 运行时编排（runner/agent/session/...）
│   ├── tools/            # Agent 工具实现与注册目录
│   ├── security/         # 路径边界/审批/shell/信任/redact/env 过滤
│   ├── mcp/              # MCP server 管理与工具桥接
│   ├── ui/               # REPL、prompt、渲染、审批 UI
│   └── skills/           # 内置技能资源
├── tests/                # pytest 单元测试（unit/ + fixtures/）
├── docs/
│   ├── adr/              # 架构决策记录 0001-0006
│   ├── agents/           # agent 协作文档（issue tracker、triage 等）
│   └── implementation-plan.md
├── .github/workflows/ci.yml
├── .claude/skills/       # Claude 侧验证技能
├── .tickets/             # /to-tickets 产出的 ticket 文件
├── .spec/                # spec 文件
├── pyproject.toml        # 构建、依赖、ruff/mypy/pytest 配置
├── uv.lock               # uv 锁文件
├── GLOSSARY.md           # 领域术语表
└── AGENTS.md             # agent 编码规范
```

## Directory Purposes

**`src/jackagent/core/`:**
- Purpose: 运行时编排层——agent 图、单轮执行、会话、压缩、记忆、模型、技能、可观测
- Contains: runner、agent、session、compaction、memory、model、skills、middleware、context、events、observability、subagents、truncation
- Key files: `src/jackagent/core/runner.py`（最大，~1289 行）、`src/jackagent/core/agent.py`、`src/jackagent/core/session.py`

**`src/jackagent/tools/`:**
- Purpose: 工具实现（fs 由 deepagents 提供，其余本地实现）与 `ToolRegistry` 风险目录
- Key files: `src/jackagent/tools/registry.py`、`src/jackagent/tools/shell.py`、`src/jackagent/tools/office.py`（~849 行，officecli 子进程）、`src/jackagent/tools/web.py`

**`src/jackagent/security/`:**
- Purpose: 全部安全横切逻辑
- Key files: `src/jackagent/security/policy.py`、`src/jackagent/security/paths.py`、`src/jackagent/security/shell.py`（~1232 行）、`src/jackagent/security/trust.py`

**`src/jackagent/ui/`:**
- Purpose: REPL 循环、prompt_toolkit 输入、text/JSON 渲染、审批与信任交互
- Key files: `src/jackagent/ui/repl.py`、`src/jackagent/ui/prompt.py`、`src/jackagent/ui/render.py`、`src/jackagent/ui/approval.py`

**`tests/`:**
- Purpose: pytest 单元测试，全部位于 `tests/unit/`；fixtures 在 `tests/fixtures/`（含 `tests/fixtures/mcp_echo_server.py`、`tests/fixtures/sample_repo/`）
- Key files: `tests/conftest.py`、`tests/unit/fakes.py`

**`docs/adr/`:**
- Purpose: 架构决策记录（`docs/adr/0001-deepagents.md` 等 6 篇）

## Key File Locations

**Entry Points:**
- `src/jackagent/cli.py`: Typer `app`，`pyproject.toml [project.scripts]` 映射 `jackagent`
- `src/jackagent/__main__.py`: `python -m jackagent`

**Configuration:**
- `pyproject.toml`: 依赖、ruff（line-length 100, py311）、mypy strict、pytest 配置
- `src/jackagent/config.py`: 配置模型 + `DEFAULT_CONFIG_TOML` 内置默认值
- `.github/workflows/ci.yml`: uv sync → ruff check/format → mypy → pytest

**Core Logic:**
- `src/jackagent/core/runner.py`: `SessionRuntime`（run_turn、审批中断、压缩）
- `src/jackagent/core/agent.py`: `build_agent`、系统提示、harness profile
- `src/jackagent/tools/registry.py`: 工具目录与风险分级
- `src/jackagent/security/policy.py`: 审批矩阵

**Testing:**
- `tests/unit/test_*.py`: 按模块一一对应（如 `tests/unit/test_runner.py`、`tests/unit/test_shell_security.py`、`tests/unit/test_policy.py`）

## Naming Conventions

**Files:**
- snake_case 模块名；工具与模块同名（如 `tools/shell.py` 提供 `run_shell`）；测试 `test_<module>.py`

**Directories:**
- 单层职责目录：`core/`、`tools/`、`security/`、`ui/`、`mcp/`

## Where to Add New Code

**新工具（agent 可调用）：**
1. 实现于 `src/jackagent/tools/<name>.py`
2. 在 `src/jackagent/tools/registry.py` `TOOL_CATALOG` 登记 `ToolMeta`（含 RiskLevel）
3. 如涉及路径/子进程，接入 `src/jackagent/security/paths.py` / `security/shell.py` / `security/env.py`
4. 测试：`tests/unit/test_<name>.py`

**新核心能力（上下文/记忆/技能类）：**
- Location: `src/jackagent/core/`；框架相关代码保持在 `core/agent.py`/`core/runner.py`/`core/model.py`/`core/middleware.py` 收口

**新安全机制：**
- Location: `src/jackagent/security/`；配置开关加入 `src/jackagent/config.py` 对应子模型

**新 CLI 子命令：**
- Location: `src/jackagent/cli.py`（Typer 命令 + `_handle_errors` 装饰器）

**新配置字段：**
- `src/jackagent/config.py` 对应 `BaseModel` 子模型；更新 `DEFAULT_CONFIG_TOML`；global-only 键经 `GlobalOnlyConfigKeyError` 约束

**新 MCP server 支持：**
- 传输逻辑在 `src/jackagent/mcp/manager.py`；配置在 `src/jackagent/config.py` `McpServerConfig`

**新测试：**
- `tests/unit/test_<module>.py`；fakes 放 `tests/unit/fakes.py`；跨进程 fixture 放 `tests/fixtures/`

**架构决策：**
- 新增 `docs/adr/NNNN-<slug>.md`

## Special Directories

**`.jackagent/`（用户主目录 / 项目内）：**
- Purpose: 全局配置、会话 JSONL、信任存储 `trusted_projects.json`、技能目录；由代码创建，不提交

**`.tickets/`、`.spec/`:**
- Purpose: agent 工作流产物（tickets、spec）；按项目约定管理

**`__pycache__/`、`.pytest_cache/`、`.ruff_cache/`、`.mypy_cache/`、`.venv/`:**
- Generated: Yes；Committed: No

---

*Structure analysis: 2026-12-27*
