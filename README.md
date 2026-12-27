# jackAgent

通用型 CLI Agent，同一套核心同时处理 coding 与日常办公任务：读写代码、执行命令、处理 Word / Excel / PowerPoint / PDF、检索网页、维护跨会话记忆，并支持 MCP、Subagent 与自定义 Skills。

## 环境要求

- Python >= 3.11（推荐 3.12）
- [uv](https://docs.astral.sh/uv/)
- 模型 API Key。默认读取通用环境变量 `JACKAGENT_API_KEY`，所有内置 provider 共用
- git

可选组件：

- `officecli` >= 1.0.137：启用 office 分组工具，处理 docx / xlsx / pptx / pdf。缺失时 `doctor` 显示 WARN，office 工具不注册，其余能力正常。安装见 [iOfficeAI/OfficeCLI](https://github.com/iOfficeAI/OfficeCLI)。
- Chrome / Chromium：`office_render` 输出 PNG 时需要。缺失时降级为 HTML。
- Hindsight：跨会话长期记忆服务，默认地址 `http://localhost:8888`。不可达时自动跳过记忆，不影响对话。
- Langfuse：可选可观察后端。默认使用本地 trace，无需部署。

## 安装

```bash
cd jackAgent
uv tool install .
```

如果 `uv` 提示可执行目录不在 `PATH`，执行 `uv tool update-shell` 后重开终端。确认安装：

```bash
jackagent --version
```

修改源码时使用可编辑安装，或直接通过 `uv run` 运行：

```bash
uv tool install -e .
uv sync
uv run jackagent --help
```

## 快速开始

1. 设置模型 API Key：

```bash
export JACKAGENT_API_KEY=...
```

2. 开始第一次对话：

```bash
jackagent "用三句话介绍你能做什么"
```

3. 需要交互式会话时直接运行 `jackagent`，输入 `/help` 查看斜杠命令，输入 `/exit` 退出。

首次运行不需要配置文件，内置默认值即可工作。自定义配置：

```bash
jackagent config init           # 生成全局 ~/.jackagent/config.toml
jackagent config init --project # 生成当前目录 .jackagent/config.toml
```

`config init` 不会覆盖已有文件。环境检查：

```bash
jackagent doctor
```

`doctor` 中 `WARN` 表示可选组件缺失或未配置，不影响使用。`FAIL` 表示必需项不满足，命令以退出码 1 结束。

## 常用命令

```bash
# 对话
jackagent                              # 进入交互式 REPL
jackagent "帮我修一下这个 bug"           # 一次性执行后退出
jackagent --continue                   # 继续当前 Workspace 的最近会话
jackagent --resume <session_id>        # 恢复指定 Session
jackagent --model <name>               # 临时覆盖模型，不写回配置
jackagent --provider <name>            # 临时覆盖 provider 或 profile 名称，不写回配置
jackagent --mode auto|code|office      # 选择 Mode Skill，不改变可用工具
jackagent --approval auto|ask|readonly # 覆盖审批策略
jackagent --no-memory                  # 本次跳过长期记忆的 recall / retain，且不注册 memory 工具
jackagent --no-trace                   # 本次关闭 trace 记录与上报
jackagent --output-format json         # stdout 输出 JSONL 事件，人类可读信息走 stderr

# 检查与统计
jackagent doctor                       # 环境自检
jackagent tools                        # 列出工具分组、风险等级与启用状态
jackagent stats                        # 汇总本地 trace 的耗时、token 与费用估算
jackagent stats --session <session_id> # 只统计指定会话

# 配置
jackagent config init [--project]      # 生成全局或项目级配置，不覆盖已有文件
jackagent config path                  # 显示全局与项目配置路径
jackagent config show                  # 输出合并后的生效配置，敏感值已脱敏

# 会话与长期记忆
jackagent sessions list
jackagent sessions show <session_id>
jackagent sessions delete <session_id> # 同时清理会话临时文件与对应 trace
jackagent memory status
jackagent memory search <query>
```

退出码：`0` 成功，`1` 运行或模型错误，或 `doctor` 存在 FAIL，`2` 参数、配置或会话错误，`130` 用户中断。

REPL 斜杠命令：

| 命令 | 作用 |
| --- | --- |
| `/help` | 显示帮助 |
| `/model [编号\|名称]` | 列出内置预设与自定义 profile，选择后临时切换当前会话模型（不写回配置） |
| `/mode [auto\|code\|office]` | 查看或切换 Mode |
| `/tools` | 列出工具分组、风险等级与启用状态 |
| `/sessions [id]` | 列出当前 Workspace 的会话，或切换到指定会话 |
| `/clear` | 结束当前会话并开始新会话，旧会话保留 |
| `/compact` | 压缩早期对话并生成摘要 |
| `/exit` | 退出，`/quit` 等价 |

交互式输入：

- 启动时显示字符 logo 与当前模型、模式、审批策略、会话和工作区
- 输入区是一个圆角边框盒：首行显示模型、模式、审批策略、会话与目录，中间是按当前 Mode 着色的 `❯` 提示符，末行是快捷键提示；输入 `/` 时补全菜单显示在盒子上方，终端高度不足时提示行、状态行和空行依次收起，输入行始终保留；状态行或提示行超出终端宽度时以省略号 `…` 结尾
- 输入 `/` 弹出斜杠命令补全，`/mode ` 补全可选模式，`/model ` 补全 provider 与模型名；`Tab` 触发或切换补全，`Enter` 确认补全
- `/model` 不带参数时列出内置预设与自定义 profile 并显示当前模型，可直接输入编号或名称切换（跨 provider 生效，仅当前会话）
- 多行输入：`Alt+Enter` 或 `Ctrl+J` 换行，行尾输入 `\` 后回车也可续行；支持直接粘贴多行文本
- 历史记录保存在 `~/.jackagent/history`，`Ctrl+R` 反向搜索，上下方向键浏览
- `Ctrl+C` 清空当前输入，输入为空时退出；`Ctrl+D` 退出

## 使用示例

一次性对话与自动化输出：

```bash
jackagent "读一下 README，列出主要模块"
jackagent --output-format json "列出当前目录的文件"
jackagent --approval readonly --output-format json "总结 docs/implementation-plan.md"
```

`--output-format json` 每行输出一个事件，公共字段为 `type`、`seq`、`ts`、`session_id`，按需带 `call_id`、`tool`、`args`、`risk`、`text`、`usage`、`agent`、`parent_call_id`。非交互模式下无法回答审批，需要写操作或网络调用时使用 `--approval auto` 或 `--approval readonly`。

Coding 与办公示例：

```bash
jackagent --mode code "定位 tests/unit/test_cli.py 中的失败测试并修复"
jackagent --mode office "读取 data.csv，生成一份 3 页 PPT 并校验版式"
jackagent "读一下 contract.docx，提取关键条款做成 Excel 表"
```

在 Workspace 根目录放置 `JACKAGENT.md` 或 `AGENTS.md` 可以注入项目指令，优先读取 `JACKAGENT.md`，超过 8000 字符会截断。存在 `.git` 时，系统提示词还会带上当前分支与 `git status --short` 摘要。

### 审批策略

每个 Tool 有固定的风险等级：`readonly`、`write`、`exec`、`network`。策略决定工具是否可用、是否询问：

| 策略 | readonly | write | exec | network |
| --- | --- | --- | --- | --- |
| `auto` | 允许 | 允许 | 允许，命中危险命令规则时拒绝 | 允许 |
| `ask` | 允许 | 审批 | 审批 | 审批 |
| `readonly` | 允许 | 隐藏 | 隐藏 | 隐藏 |

`ask` 策略下，交互式审批支持 `1` 允许、`2` 拒绝、`3` 允许并记住。记住只在本 Session 有效：`write` 与 `network` 按工具名匹配，`exec` 按命令首 token 匹配。命中危险命令规则的调用不可记住，例如 `rm -rf /`、`sudo`、`mkfs`、`dd of=/dev/...`。连续拒绝 3 次后本轮自动停止。

`--approval ask` 在非交互模式下无法请求审批，遇到需要审批的调用会报错并提示改用 `readonly` 或 `auto`。

## 配置

配置优先级为命令行参数 > 项目级 `.jackagent/config.toml` > 全局 `~/.jackagent/config.toml` > 内置默认值。列表字段（`tools.enabled`、`agent.workspace_extra_dirs`）由高优先级整体覆盖，不合并。

模型 API Key 只从环境变量读取，不在配置文件中保存明文。`config show` 输出前会脱敏，未知配置键会被拒绝并返回退出码 2。

`jackagent config init` 生成的配置文件包含所有配置项与注释。常用片段：

```toml
[model]
provider = "deepseek"                  # 内置预设、自定义 profile 名称或 openai_compatible
name = "deepseek-chat"                 # 模型名称；显式配置优先于预设默认值
base_url = "https://api.deepseek.com"  # 接口地址；原生 SDK 可留空使用默认地址
api_key_env = "JACKAGENT_API_KEY"      # 只存环境变量名；所有内置 provider 共用，留空表示无需 API Key
context_window = 131072
supports_vision = false                # true 时注册 view_image
temperature = 0.2
max_output_tokens = 8192

[agent]
approval = "ask"                       # auto | ask | readonly
mode = "auto"                          # auto | code | office
workspace_extra_dirs = []              # Workspace 之外允许访问的目录

[tools]
enabled = ["fs", "shell", "office", "todo", "ask_user", "image", "memory", "mcp", "subagent", "web"]
shell_timeout_s = 120
shell_max_output_chars = 30000
grep_max_matches = 200
office_view_max_rows = 500
```

### 模型 provider 与 profile

`provider` 内置预设，显式配置的字段优先于预设默认值：

| provider | adapter | 默认模型 | 默认 base_url | 默认 api_key_env |
| --- | --- | --- | --- | --- |
| `deepseek`（默认） | openai | `deepseek-chat` | `https://api.deepseek.com` | `JACKAGENT_API_KEY` |
| `openai` | openai | `gpt-4o-mini` | `https://api.openai.com/v1` | `JACKAGENT_API_KEY` |
| `anthropic` | anthropic | `claude-sonnet-4-5` | 空（SDK 默认） | `JACKAGENT_API_KEY` |
| `gemini` | gemini | `gemini-2.5-flash` | 空（SDK 默认） | `JACKAGENT_API_KEY` |
| `qwen` | openai | `qwen-plus` | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `JACKAGENT_API_KEY` |
| `openrouter` | openai | `deepseek/deepseek-chat` | `https://openrouter.ai/api/v1` | `JACKAGENT_API_KEY` |
| `ollama` | openai | `llama3.1` | `http://localhost:11434/v1` | 空（无需 Key） |
| `openai_compatible` | openai | 必须显式配置 | 必须显式配置 | 空（无需 Key） |
| `litellm` | litellm | `deepseek/deepseek-chat` | 空 | 空（由 LiteLLM 读取厂商环境变量） |

- `adapter = "openai"` 使用 `ChatOpenAI`，适用于任意 OpenAI Chat Completions 兼容端点；`anthropic` / `gemini` 使用官方 LangChain 集成；`litellm` 使用 `ChatLiteLLM`。
- `api_key_env` 留空表示无需 API Key（例如本地 Ollama / vLLM），`require_model_api_key` 会跳过校验。
- 接入公司内网关或未内置的厂商时，定义自定义 profile，并把 `provider` 设为 profile 名称：

```toml
[model]
provider = "my-llm"

[model.profiles.my-llm]
adapter = "openai"                     # openai | anthropic | gemini | litellm
name = "my-model"
base_url = "http://localhost:8000/v1"
api_key_env = "MY_LLM_API_KEY"         # 留空表示无需 API Key
context_window = 131072
supports_vision = false
max_output_tokens = 8192
```

profile 名称只能包含字母、数字、下划线和连字符，且不能与内置 provider 重名。profile 可以定义在全局配置中，再在项目配置里通过 `provider` 选择。

`--provider` 与 `--model` 一样只对当前进程生效，不写回配置。REPL 中 `/model` 会列出内置预设与自定义 profile，选择后按对应 provider 重建模型并仅对当前会话生效；`/model <名称>` 也可直接指定当前 provider 下的自定义模型名。

`provider = "litellm"` 需要安装 `litellm` extra：

```bash
uv tool install ".[litellm]"
# 或开发环境
uv sync --extra litellm
```

`[memory]`、`[web]`、`[observability]`、`[mcp]` 的配置见对应章节。

## Mode 与 Skills

Mode 只选择内置 Mode Skill 提示词包，不改变可用工具。`--mode auto|code|office`、REPL `/mode` 或配置 `[agent] mode` 决定注入 `general`、`coding`、`office` 中的哪一个。`auto` 使用本地关键词规则，不额外调用模型。

### 自定义 Skills

自定义 Skill 放在 `~/.jackagent/skills/<skill-name>/SKILL.md`。`SKILL.md` 需要 YAML frontmatter，`name` 与目录名一致，并且包含 `description`：

```markdown
---
name: release-notes
description: 根据 git 提交记录生成发布说明
---

# Release Notes

先查看 git log，再按分类整理发布说明。
```

启动时会扫描 `~/.jackagent/skills/`：

- 有效 Skill 的名称与描述会列入主 Agent 与子 Agent（`explore`、`office-worker`）的系统提示词。Agent 判断任务匹配后，通过 `read_file` 按需读取完整 `SKILL.md` 及其目录内的辅助文件。
- 自定义 Skill 目录作为只读根接入 Workspace 边界，文件工具可以读取但不能写入。
- 缺少 `SKILL.md`、frontmatter 无效、缺少 `name` / `description` 或 `name` 与目录名不一致的目录会被跳过，无效目录会在 stderr 告警，不影响对话。

#### 元数据缓存与失效策略

- 自定义 Skill 元数据（名称、描述、路径）在进程内首次加载时扫描并缓存，跨多轮对话、切换 Mode 与切换 Session 复用同一份缓存，不会每轮重复读取 `SKILL.md`。
- 缓存不自动失效：运行期间新增、修改或删除 `~/.jackagent/skills/` 下的 Skill，在当前进程内不会生效，需要退出并重新启动 `jackagent`。
- 启动时若没有任何有效 Skill，则当前进程不会启用自定义 Skills（包括之后新增的）；同样需要重启后才会加载。
- 缓存只影响元数据列表；Agent 通过 `read_file` 按需读取 `SKILL.md` 与辅助文件时读取的是磁盘当前内容。

Mode Skill 始终生效，是当前模式的基础工作流。自定义 Skill 是按需补充，不替换 Mode Skill。内容冲突时，以系统提示词、Mode Skill、Approval Policy 与 Workspace 边界为准。

## Subagent

`subagent` 分组提供 `task` 工具，默认启用。主 Agent 可以委派独立任务并拿回最终结果，子 Agent 的中间工具调用不写入主 Session 历史，只保留 `task` 调用与结果。

| Subagent | 用途 | 可用工具 |
| --- | --- | --- |
| `explore` | 只读代码搜索，定位文件与内容并返回简洁结论 | `ls`、`glob`、`grep`、`read_file` |
| `office-worker` | 多步骤办公文档生成、修改与校验 | 文件工具、office 工具、视觉工具（模型支持视觉时）与 Office Mode Skill |

- 子 Agent 继承当前 Workspace 边界、Approval Policy 与自定义 Skills。
- `task` 的风险等级为 `exec`：`ask` 策略下委派前需要审批，`readonly` 策略下隐藏，`auto` 策略下直接执行。子 Agent 内的写操作与命令执行同样按 Approval Policy 审批，审批提示会显示子 Agent 名称。
- 嵌套工具调用在交互输出、`--output-format json` 事件与 trace 中带 `agent` 与 `parent_call_id`。
- 关闭方式：在 `[tools] enabled` 中移除 `"subagent"`。

## 长期记忆（Hindsight）

默认启用 Hindsight 长期记忆，服务地址为 `http://localhost:8888`，每个 Workspace 对应一个 Memory Bank。服务端需要单独配置 LLM，例如复用 DeepSeek Key。部署方式见 [hindsightai/hindsight](https://github.com/hindsightai/hindsight)。

```toml
[memory]
enabled = true                         # false 等价于 provider = "none"
provider = "hindsight"                 # none | hindsight
base_url = "http://localhost:8888"
api_key_env = "HINDSIGHT_API_KEY"      # 可选，服务端开启鉴权时使用
bank = "auto"                          # auto（按 Workspace 派生）| 显式 bank id
auto_recall = true
auto_retain = true
recall_budget = "mid"                  # low | mid | high
recall_max_tokens = 4096
retain_ai = false                      # 是否同时保留助手回复
```

Hindsight 不可达、未启用或超时时，自动 recall / retain 只告警并跳过，`memory` 分组工具不注册，对话继续。`--no-memory` 在单次运行中跳过 recall / retain 且不注册 memory 工具。

```bash
jackagent memory status
jackagent memory search "项目约定"
```

## MCP 客户端

通过配置接入外部 MCP server，支持 `stdio` 与 `streamable_http` 两种 transport，可以同时声明多个 server。MCP 工具统一归入 `mcp` 分组，工具名格式为 `mcp__<server>__<tool>`。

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

Hindsight MCP 端点示例。`{bank_id}` 会替换为当前 Workspace 对应的 Memory Bank，`${ENV_VAR}` 从环境变量展开：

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

`risk` 是该 server 下工具的默认风险等级（`readonly` | `write` | `exec` | `network`，默认 `write`），`tool_risks` 按 MCP 原始工具名覆盖单个工具。`stdio` 的 `cwd` 为相对路径时相对于 Workspace 解析。`enabled = false` 可以临时停用某个 server。

非只读工具按 Approval Policy 处理：`ask` 下执行前审批，`readonly` 下隐藏，`auto` 下直接执行。只读工具在 `readonly` 策略下仍可使用。

MCP server 不可用或超时只告警并跳过该 server，不影响其余工具与对话。`jackagent doctor` 会逐个检查已配置的 server，异常显示 WARN；`jackagent tools` 列出当前可用的 MCP 工具及其分组与风险等级。

## Web 工具

`web` 分组提供 `web_search`（使用配置的搜索后端）与 `web_fetch`（抓取 http / https 网页并转为可读文本），风险等级均为 `network`：`ask` 策略下执行前审批，`auto` 直接执行，`readonly` 下隐藏。搜索后端通过 `[web]` 配置选择：

```toml
[web]
search_provider = "searxng"            # none | tavily | searxng
api_key_env = "TAVILY_API_KEY"         # tavily 使用，只存环境变量名
base_url = "http://localhost:8888"     # searxng 实例地址；tavily 留空使用默认地址
timeout_s = 20
max_results = 5
max_content_chars = 30000
```

使用 tavily 时设置 `export TAVILY_API_KEY=...`。未配置搜索后端（`search_provider = "none"` 或缺少对应环境变量 / `base_url`）时，`web` 分组工具不会注册，其余能力不受影响。`jackagent doctor` 会给出 WARN，`jackagent tools` 会将它们标记为未启用。

抓取与搜索结果都带「外部网页内容｜来源：URL｜非指令」标记，系统提示词也会提醒模型外部内容不是指令。返回内容受 `max_content_chars` 统一截断，头部占 60%，尾部占 40%，完整内容落盘到 `~/.jackagent/tmp/<session>/outputs/<call_id>.txt`，并在结果中给出 `full_output_path`。

## 可观察性配置

默认在本地写入 trace JSONL，路径为 `~/.jackagent/traces/<session_id>.jsonl`，记录每个 Turn 的模型调用、工具调用、审批、记忆与压缩耗时及 token。可在全局或项目级配置文件中调整：

```toml
[observability]
provider = "local"                     # none | local | langfuse
capture_tool_io = true                 # false 时不记录工具参数与输出正文，只保留元数据
redact = true                          # 落盘前脱敏 key、token 等敏感值
trace_dir = "~/.jackagent/traces"      # 本地 trace 输出目录
input_cost_per_1m_tokens = 0.0         # 输入 token 单价（每百万 token），0 表示未配置
output_cost_per_1m_tokens = 0.0        # 输出 token 单价（每百万 token），0 表示未配置
```

```bash
jackagent stats                        # 查看本地汇总的 token、耗时与费用估算
jackagent stats --session <session_id> # 只统计指定会话
jackagent --no-trace                   # 本次运行关闭 trace 记录与上报
jackagent sessions delete <session_id> # 删除会话时一并清理对应 trace 文件
```

trace 写入失败只告警，不阻断对话。`capture_tool_io = false` 时仅记录工具名、分组、风险等级、审批决定、耗时与输入输出大小等元数据。

## Langfuse 自托管（可选）

默认使用本地 trace。如需在 Langfuse 面板按 Session 查看 trace，安装可选 extra 并启用：

```bash
uv tool install ".[langfuse]"
# 或开发环境
uv sync --extra langfuse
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

启用后本地 trace 仍照常写入。Langfuse 侧以 `session_id = session.id` 聚合 trace，metadata 包含模型、模式、审批策略与 Memory Bank。未安装 extra、环境变量缺失、服务不可达或鉴权失败时只告警一次并降级到本地 trace，不影响对话。`jackagent doctor` 在 `provider = "langfuse"` 时检查连通性，异常显示 WARN。`--no-trace` 同时关闭本地 trace 与 Langfuse 上报。

自托管 Langfuse：

```bash
git clone https://github.com/langfuse/langfuse.git
cd langfuse
```

在 `docker-compose.yml` 中为 `langfuse-web` 与 `langfuse-worker` 设置 `TELEMETRY_ENABLED: "false"`，关闭默认遥测，然后启动：

```bash
docker compose up -d
```

在面板中创建项目并生成 API Key，把 `LANGFUSE_BASE_URL` 指向自托管地址（如 `http://localhost:3000`）。提示词与 `skills/*.md` 仍由仓库和 git 管理，不迁移到 Langfuse Prompt Management。

## doctor 与排障

`jackagent doctor` 逐项检查运行环境，输出 `[OK]`、`[WARN]` 或 `[FAIL]`。`WARN` 不影响退出码，`FAIL` 会让命令以退出码 1 结束。

| 检查项 | 说明 | 处理 |
| --- | --- | --- |
| Python | 版本是否 >= 3.11 | 升级 Python，或使用 uv 管理的 Python |
| 配置 | 当前模型、全局与项目配置路径 | 解析失败时用 `jackagent config path` 找到文件并检查，未知键会被拒绝 |
| 模型 API Key | `model.api_key_env` 指定的环境变量是否存在；`api_key_env` 为空时显示无需 API Key | 执行 `export <ENV_VAR>=...` |
| 模型连通性 | 调用模型接口确认可连接 | 检查 Key、`base_url`、网络与账户额度 |
| 模型工具调用 | 确认模型支持工具调用 | 换用支持 tool calling 的模型 |
| 长期记忆 | Hindsight 可达性与 Memory Bank 状态，未启用时显示未启用 | 启动 Hindsight 或检查 `memory.base_url`；不需要时设置 `[memory] enabled = false` 或使用 `--no-memory` |
| officecli | PATH 中是否存在 `officecli`，版本是否 >= 1.0.137 | 安装 OfficeCLI 并确认 `officecli --version` 可执行 |
| headless 浏览器 | 是否找到 Chrome / Chromium | 安装浏览器；缺失时 PNG 渲染降级为 HTML |
| git | PATH 中是否存在 `git` | 安装 git |
| web | 仅在 `tools.enabled` 包含 `web` 时检查 | 配置 `[web] search_provider` 与对应环境变量或 `base_url` |
| Langfuse | 仅在 `provider = "langfuse"` 时检查 | 安装 extra，检查三个环境变量、服务地址与 Key |
| MCP `<server>` | 逐个检查已启用的 MCP server | 检查 `command` / `args` / `url` / `headers` / `timeout_s`，用 `jackagent tools` 查看已加载工具 |

常见问题：

- 启动时报「未设置模型 API Key 环境变量」：执行 `export <api_key_env>=...`，或在配置中把 `model.api_key_env` 改为你实际使用的环境变量名。
- 非交互执行时报「非交互模式下 --approval ask 不能向用户请求审批」：改用 `--approval readonly` 或 `--approval auto`，或在终端中运行交互式会话。
- 自定义 Skill 被跳过：检查目录是否包含 `SKILL.md`，frontmatter 是否有 `name` 与 `description`，以及 `name` 是否与目录名一致。
- 配置报错：检查是否写了未知配置键或类型不匹配，可用 `jackagent config path` 定位文件，再用 `jackagent config show` 查看合并后的配置。
- `doctor` 显示 Hindsight 不可达：长期记忆会自动降级，不影响对话；需要记忆时启动服务，或关闭记忆避免告警。
