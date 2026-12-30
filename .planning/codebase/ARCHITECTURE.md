---
last_mapped_commit: 9b688556c3466812bb06eeecb0caacb662543cbe
last_mapped_at: 2026-12-27
---
<!-- refreshed: 2026-12-27 -->
# Architecture

**Analysis Date:** 2026-12-27

## System Overview

jackAgent 是一个中文优先的通用型 CLI Agent，基于 deepagents（LangGraph + LangChain harness）构建。

```text
┌──────────────────────────────────────────────────────────────────┐
│                        CLI / REPL 层                             │
│  `src/jackagent/cli.py`  `src/jackagent/ui/repl.py`              │
│  `src/jackagent/ui/prompt.py`  `ui/render.py`  `ui/approval.py`  │
├──────────────────────────────────────────────────────────────────┤
│                      运行时编排层 (core)                          │
│  `core/runner.py` (SessionRuntime)   `core/agent.py` (图构建)     │
│  `core/compaction.py`  `core/session.py`  `core/memory.py`       │
│  `core/model.py`  `core/skills.py`  `core/observability.py`      │
│  `core/middleware.py`  `core/context.py`  `core/events.py`       │
├──────────────────┬───────────────────────────┬───────────────────┤
│  工具层 (tools)   │   安全层 (security)        │  MCP (`mcp/`)     │
│  `tools/*`        │   `security/*`             │  `mcp/manager.py` │
├──────────────────┴───────────────────────────┴───────────────────┤
│        外部服务：LLM API / Hindsight 记忆 / Langfuse /            │
│        MCP servers / 子进程 (shell, officecli)                    │
└──────────────────────────────────────────────────────────────────┘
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

**Overall:** 分层 CLI agent：Typer CLI → REPL/Renderer → SessionRuntime 编排 → deepagents/LangGraph 图 → 工具 + 安全守卫 → 外部服务。

**Key Characteristics:**
- 框架依赖（deepagents/LangChain/LangGraph）收口在 `core/agent.py`、`core/runner.py`、`core/model.py`、`core/middleware.py`（ADR `docs/adr/0001-deepagents.md`）。
- 安全为横切关注点：所有工具经 `ToolRegistry` 风险分级 + `ApprovalPolicyEngine` 审批 + `WorkspaceBoundary` 路径限制。
- 会话历史以 JSONL 记录流持久化，进程重启后重建。

## Layers

**CLI/REPL 层：**
- Purpose: 用户交互、命令解析、输出渲染（text/JSON 双 renderer）
- Location: `src/jackagent/cli.py`, `src/jackagent/ui/`
- Depends on: core 层（SessionRuntime、SessionStore）、security（trust/policy）

**运行时编排层：**
- Purpose: 组装 agent 图、驱动单轮流式执行、处理审批中断、压缩与记忆
- Location: `src/jackagent/core/`
- Depends on: tools、security、mcp、config

**工具层：**
- Purpose: 实现 fs/shell/web/office/image/memory/ask_user 工具；注册到 `ToolRegistry`
- Location: `src/jackagent/tools/`
- Depends on: security、config；`tools/shell.py` 与 `tools/office.py` 派生子进程

**安全层：**
- Purpose: 路径边界、审批矩阵、shell 威胁检测、信任与 redact、环境变量过滤
- Location: `src/jackagent/security/`

**MCP 层：**
- Purpose: 将外部 MCP server 工具桥接为 LangChain `StructuredTool`
- Location: `src/jackagent/mcp/manager.py`

## Data Flow

### Primary Request Path（单轮对话）

1. 用户输入 → REPL (`src/jackagent/ui/repl.py` `run_repl`)
2. `SessionRuntime.run_turn(user_text)` (`src/jackagent/core/runner.py:448`)
3. 自动技能匹配 → 记忆 recall 注入 (`src/jackagent/core/memory.py`) → 构建 agent 输入
4. deepagents 图流式执行（`src/jackagent/core/agent.py` `build_agent`，thread_id = session_id）
5. 工具调用经 `PolicyGuardMiddleware`/`WorkspaceGuardMiddleware`（`src/jackagent/core/middleware.py`）+ `ApprovalPolicyEngine` 审批
6. 高风险操作触发 LangGraph interrupt → `src/jackagent/core/runner.py` `_handle_interrupt` 恢复
7. 事件流（`src/jackagent/core/events.py`）→ Renderer 输出；记录写入 Session JSONL（`src/jackagent/core/session.py`）
8. 超阈值时 `_auto_compact` 压缩历史（`src/jackagent/core/compaction.py`）

### Session 持久化

1. `SessionStore` 读写 `~/.jackagent/sessions/<id>.jsonl`（`src/jackagent/core/session.py`）
2. 大型工具结果 offload 至 `~/.jackagent/tmp/<session>/`，正文记录索引
3. 重启后 `history_from_records` 重建 LangChain 消息历史（`src/jackagent/core/runner.py:109`）

**State Management:**
- 无全局可变单例；`SessionRuntime` 持有会话内状态
- LangGraph 检查点用 `InMemorySaver`（`src/jackagent/core/agent.py`），跨进程恢复靠 JSONL 重建

## Key Abstractions

**Event / EventFactory：** 轮内事件流（token、tool call、approval 等），`src/jackagent/core/events.py`；REPL/Renderer 只消费事件。

**ToolRegistry + ToolMeta + RiskLevel：** 工具元数据目录与启用过滤，`src/jackagent/tools/registry.py`；新增工具必须登记风险级别。

**ApprovalPolicyEngine：** 策略×风险矩阵 → allow/ask/deny，`src/jackagent/security/policy.py`；支持 remember 粒度（ADR `docs/adr/0005-project-config-trust-and-remember-granularity.md`）。

**WorkspaceBoundary：** FS 路径参数白名单校验，`src/jackagent/security/paths.py`。

**Config（Pydantic, extra=forbid）：** 分层配置（CLI > 项目 `.jackagent/config.toml`（需信任）> 全局 `~/.jackagent/config.toml` > 默认），`src/jackagent/config.py:433`。

**SessionRecord 体系：** 用户/助手/工具调用/结果/审批/摘要记录的 dataclass 集合，`src/jackagent/core/session.py`。

## Entry Points

**CLI 主入口：**
- Location: `src/jackagent/cli.py`（`pyproject.toml [project.scripts]`: `jackagent = "jackagent.cli:app"`）
- Triggers: 终端命令 `jackagent ...`
- Responsibilities: root callback（`@app.callback(invoke_without_command=True)`，cli.py:208，`subcommand_metavar="[PROMPT] COMMAND [ARGS]..."`）：带 PROMPT 参数经 `_run_one_shot` 一次性执行后退出（cli.py:325），无 PROMPT 进入 REPL（`run_repl`，cli.py:330，UI 在 `src/jackagent/ui/repl.py`）；选项 `--model --provider --resume --continue --output-format --approval --mode --no-memory --no-trace --trust-project-config --version/-V`；子命令 `tools`（cli.py:521）/`stats`（cli.py:783）/`doctor`（cli.py:1222）与三组子应用 `config`（init/path/show/trust/untrust）、`sessions`（list/show/delete）、`memory`（status/search/list/delete/clear）；MCP 没有子命令，仅是 doctor 的检查项（`_check_mcp`，cli.py:1183）；错误→退出码（`ExitCode`）

**python -m：**
- Location: `src/jackagent/__main__.py`

## Architectural Constraints

- **Threading:** 主流程单线程同步；`McpManager` 在专用 daemon 线程运行 asyncio loop（`src/jackagent/mcp/manager.py:143`），主线程经 `run_coroutine_threadsafe` 通信。
- **Python 版本:** `>=3.11`，全模块使用 `from __future__ import annotations`。
- **配置不可放宽:** 项目级配置只能收紧审批策略，放宽需 CLI 参数（`src/jackagent/config.py` 顶部说明）。
- **敏感变量:** 子进程默认不继承名称含 KEY/SECRET/TOKEN/PASSWORD 的环境变量；放行需 `shell_env_passthrough`（项目级禁止设置）。

## Anti-Patterns

### 绕过 ToolRegistry 添加工具

**What happens:** 直接把 `BaseTool` 加进 agent。
**Why it's wrong:** 绕过风险分级与审批矩阵，破坏安全模型。
**Do this instead:** 在 `src/jackagent/tools/registry.py` `TOOL_CATALOG` 登记元数据，经 `SessionRuntime._resolve_registry` 装配。

### 在 core 收口文件之外直接调用 deepagents/LangGraph 内部 API

**What happens:** 在 tools/ui 层 import LangGraph 内部类型。
**Why it's wrong:** 框架收口被破坏，升级 deepagents 时回归面扩大（`docs/adr/0001-deepagents.md`）。
**Do this instead:** 经 `src/jackagent/core/agent.py`、`core/runner.py`、`core/model.py`、`core/middleware.py` 的公开接口。

## Error Handling

**Strategy:** 异常类型分层（`ConfigError`、`SessionError`、`ModelError`、`ApprovalError`、`WorkspaceBoundaryError` 等），CLI 层统一捕获并映射到 `ExitCode`（`src/jackagent/cli.py` `_handle_errors`）。

**Patterns:**
- 模型错误分类为错误码（auth/rate_limit/context_length/network/...），`src/jackagent/core/model.py` `classify_model_error`
- 限流自动重试（初始 1s，最多 4 次），`src/jackagent/core/model.py`

## Cross-Cutting Concerns

**Logging:** 面向用户的 Rich 输出；trace 经 `TraceRecorder` 写 JSONL + 可选 Langfuse（`src/jackagent/core/observability.py`）。
**Validation:** Pydantic strict 模型 + `extra="forbid"`；路径经 `wcmatch` glob 白名单。
**Authentication:** API key 仅经环境变量引用（`api_key_env`，默认 `JACKAGENT_API_KEY`），配置值经 `src/jackagent/security/redact.py` 脱敏后才落盘/展示。

---

*Architecture analysis: 2026-12-27*
