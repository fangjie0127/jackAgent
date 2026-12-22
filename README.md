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
