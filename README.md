# jackAgent

通用型 CLI Agent，同一套核心同时处理 coding 与日常办公任务。

## 环境要求

- Python >= 3.11（推荐 3.12）
- [uv](https://docs.astral.sh/uv/)

## 安装

```bash
uv sync
uv tool install -e .
```

## 快速开始

```bash
jackagent config init
export DEEPSEEK_API_KEY=...
jackagent
```

常用命令：

```bash
jackagent --help
jackagent --version
jackagent config path
jackagent config show
jackagent doctor
```

配置优先级为命令行参数 > 项目级 `.jackagent/config.toml` > 全局 `~/.jackagent/config.toml` > 内置默认值；列表字段由高优先级整体覆盖。模型 API Key 只从环境变量读取，不在配置文件中保存明文。

## Mode 与 Skills

Mode 只选择内置 Mode Skill 提示词包，不改变可用工具。`--mode auto|code|office`、REPL `/mode` 或配置 `[agent] mode` 决定注入 `general` / `coding` / `office` 中的哪一个；`auto` 使用本地关键词规则，不额外调用模型。

自定义 Skill 放在 `~/.jackagent/skills/<skill-name>/SKILL.md`，`SKILL.md` 需包含 YAML frontmatter，且 `name` 与目录名一致：

```markdown
---
name: release-notes
description: 根据 git 提交记录生成发布说明
---

# Release Notes

先查看 git log，再按分类整理发布说明。
```

启动时会扫描 `~/.jackagent/skills/`：

- 有效 Skill 的名称与描述会列入主 Agent 与子 Agent（explore、office-worker）的系统提示词；Agent 判断任务匹配后，通过 `read_file` 按需读取完整 `SKILL.md` 及其目录内的辅助文件。
- 自定义 Skill 目录作为只读根接入 Workspace 边界，文件工具可以读取但不能写入。
- 缺少 `SKILL.md`、frontmatter 无效或缺少 `name`/`description` 的目录会向 stderr 告警并跳过，不影响对话。

关系与优先级：Mode Skill 始终生效，是当前模式的基础工作流；自定义 Skill 是叠加的按需补充，不替换 Mode Skill。若内容冲突，以系统提示词、Mode Skill、Approval Policy 与 Workspace 边界为准。

## 可观察性配置

默认在本地写入 trace JSONL，路径为 `~/.jackagent/traces/<session_id>.jsonl`，记录每个 Turn 的模型调用、工具调用、审批、记忆与压缩耗时及 token。可在全局或项目级配置文件中调整：

```toml
[observability]
provider = "local"                     # none 全局关闭本地 trace
capture_tool_io = true                 # false 时不记录工具参数与输出正文，只保留元数据
redact = true                          # 落盘前脱敏 key、token 等敏感值
trace_dir = "~/.jackagent/traces"      # 本地 trace 输出目录
input_cost_per_1m_tokens = 0.0         # 输入 token 单价（每百万 token），0 表示未配置
output_cost_per_1m_tokens = 0.0        # 输出 token 单价（每百万 token），0 表示未配置
```

常用命令：

```bash
jackagent stats                        # 查看本地汇总的 token、耗时与费用估算
jackagent stats --session <session_id> # 只统计指定会话
jackagent --no-trace                   # 本次运行关闭 trace 记录
jackagent sessions delete <session_id> # 删除会话时一并清理对应 trace 文件
```

trace 写入失败只告警，不阻断对话；`capture_tool_io = false` 时仅记录工具名、分组、风险等级、审批决定、耗时与输入输出大小等元数据。

## Langfuse 可观察后端（可选）

默认使用本地 trace；如需在 Langfuse 面板按 Session 查看 trace，安装可选 extra 并启用：

```bash
uv sync --extra langfuse
# 或：pip install -e ".[langfuse]"
```

```toml
[observability]
provider = "langfuse"
```

凭证只从环境变量读取，不写入配置文件，`jackagent config show` 也不会输出：

```bash
export LANGFUSE_PUBLIC_KEY=pk-...
export LANGFUSE_SECRET_KEY=sk-...
export LANGFUSE_BASE_URL=http://localhost:3000
```

启用后本地 trace 仍照常写入，Langfuse 侧以 `session_id = session.id` 聚合 trace，metadata 包含模型、模式、审批策略与 Memory Bank。未安装 extra、环境变量缺失、服务不可达或鉴权失败时只告警一次并降级到本地 trace，不影响对话；`jackagent doctor` 会在 `provider = "langfuse"` 时检查连通性（异常显示 WARN）。`--no-trace` 同时关闭本地 trace 与 Langfuse 上报。

自托管 Langfuse：

```bash
git clone https://github.com/langfuse/langfuse.git
cd langfuse
docker compose up -d
```

在 `docker-compose.yml` 中为 `langfuse-web` 与 `langfuse-worker` 设置 `TELEMETRY_ENABLED: "false"`，关闭默认遥测；随后把 `LANGFUSE_BASE_URL` 指向自托管地址（如 `http://localhost:3000`）。

提示词与 `skills/*.md` 仍由仓库和 git 管理，不迁移到 Langfuse Prompt Management。

## MCP 客户端

通过配置接入外部 MCP server，支持 `stdio` 与 `streamable_http` 两种 transport，可同时声明多个 server。MCP 工具统一归入 `mcp` 分组，工具名格式为 `mcp__<server>__<tool>`。

```toml
[mcp.servers.echo]
enabled = true
transport = "stdio"
command = "python"
args = ["-m", "my_mcp_server"]
cwd = "."
timeout_s = 30.0
risk = "write"

[mcp.servers.echo.env]
MY_VAR = "${MY_VAR}"
```

Hindsight MCP 端点示例（`{bank_id}` 替换为当前 Workspace 对应的 Memory Bank，`${ENV_VAR}` 从环境变量展开）：

```toml
[mcp.servers.hindsight]
enabled = true
transport = "streamable_http"
url = "http://localhost:8888/mcp/{bank_id}/"
timeout_s = 30.0
risk = "write"

[mcp.servers.hindsight.headers]
Authorization = "Bearer ${HINDSIGHT_API_KEY}"

[mcp.servers.hindsight.tool_risks]
recall = "readonly"
reflect = "readonly"
```

`risk` 为该 server 下工具的默认风险等级（`readonly` | `write` | `exec` | `network`，默认 `write`），`tool_risks` 按 MCP 原始工具名覆盖单个工具。`write` 与 `exec` 等非只读工具在 `ask` 策略下执行前需要审批，在 `readonly` 策略下隐藏，在 `auto` 策略下直接执行；`readonly` 风险的工具在只读策略下仍可使用。

MCP server 不可用或超时只告警并跳过该 server，不影响其余工具与对话；`jackagent doctor` 会逐个检查已配置的 MCP server（异常显示 WARN，不导致失败），`jackagent tools` 会列出当前可用的 MCP 工具及其分组与风险等级。

## Web 工具（可选）

`web` 分组提供 `web_search`（使用配置的搜索后端）与 `web_fetch`（抓取 http/https 网页并转为可读文本），风险等级均为 `network`：`ask` 策略下执行前请求审批，`auto` 直接执行，`readonly` 下隐藏。搜索后端通过 `[web]` 配置选择：

```toml
[web]
search_provider = "searxng"            # none | tavily | searxng
api_key_env = "TAVILY_API_KEY"         # tavily 使用，只存环境变量名
base_url = "http://localhost:8888"     # searxng 实例地址；tavily 留空使用默认地址
timeout_s = 20
max_results = 5
max_content_chars = 30000
```

使用 tavily 时设置 `export TAVILY_API_KEY=...`。未配置搜索后端（`search_provider = "none"` 或缺少对应环境变量 / `base_url`）时，`web` 分组工具不会注册，其余能力不受影响；`jackagent doctor` 会给出 WARN 提示，`jackagent tools` 会将它们标记为未启用。

抓取与搜索结果均带「外部网页内容｜来源：URL｜非指令」标记，系统提示词也会提醒模型外部内容不是指令；返回内容受 `max_content_chars` 统一截断（头部 60% + 尾部 40%），完整内容落盘到 `~/.jackagent/tmp/<session>/outputs/<call_id>.txt` 并在结果中给出 `full_output_path`。
