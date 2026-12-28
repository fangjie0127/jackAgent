---
name: verify-jackagent
description: "驱动 jackAgent 真实 CLI/REPL 并证明行为：一次性对话、REPL 会话、doctor、会话恢复、记忆降级。当需要验证 jackAgent 的用户可见行为（而非 pytest 单元行为）时使用；模型指向本地 mock，无需真实 API key。"
---

# verify-jackagent

jackAgent 的用户表面是 CLI：一次性执行 `jackagent "文本"`、交互 REPL（`jackagent`）、管理子命令（`doctor` / `config` / `memory` / `mcp`）。本 skill 用隔离的 `HOME` + 工作区 + 本地 mock 模型服务驱动真实进程并留下证据。

## 核心事实（先读）

- 进程入口 `jackagent`（`uv run jackagent` 或已 editable 安装）。**状态三要素**：`$HOME/.jackagent/`（config.toml、sessions/、tmp/、traces/）+ cwd（即 Workspace）+ 环境变量。换一对 `HOME` 和 cwd 就得到一个全新实例，实例之间可并行。
- REPL 在 **stdin 非 TTY 时退化为 plain 模式**：prompt 写到 **stderr**，逐行读 stdin。所以 `printf '…\n/exit\n' | jackagent` 就能驱动 REPL，不需要 PTY。prompt_toolkit（补全/渲染）只在 TTY 下启用——验证渲染层本身才需要 PTY（见 Gotchas）。
- 模型经 OpenAI 兼容协议（`ChatOpenAI(streaming=True)`）访问，`base_url` 可配。LLM API 是生产边界，把它 mock 掉是合法隔离：本 skill 附带的 helper 是一个按请求序号返回预设回复的 SSE 服务。
- Hindsight（默认 `localhost:8888`）是唯一共享外部服务。验证配置里 `[memory] enabled = false`，测记忆功能时才开启（见 features/memory-degradation.md）。
- 非交互（stdin 非 TTY）下 `ask` 审批策略遇到写/执行操作**报错拒绝（fail-closed）是文档化行为，不是 bug**。

## Launch

每次验证运行新建一套沙箱（`RUN_ID` 用时间戳保证可并行）：

```bash
RUN_ID=$(date +%s)
ROOT=/tmp/jackagent-verify-$RUN_ID
HOME_DIR=$ROOT/home; WORKSPACE=$ROOT/ws; mkdir -p "$HOME_DIR" "$WORKSPACE"
ARTIFACTS=/tmp/jackagent-verify-artifacts-$RUN_ID; mkdir -p "$ARTIFACTS"
MOCK_LOG=$ARTIFACTS/mock-requests.jsonl; : > "$MOCK_LOG"
```

启动 mock 模型（端口避开常用服务，例如 18888）：

```bash
python3 .claude/skills/verify-jackagent/helpers/mock_model.py 18888 "$MOCK_LOG" \
  "模拟回复一：已收到你的请求。" "模拟回复二：这是第二轮。" &
MOCK_PID=$!; echo "$MOCK_PID" > "$ARTIFACTS/mock.pid"
```

写验证配置（`$HOME_DIR/.jackagent/config.toml`，目录要先建）：

```toml
[model]
provider = "openai_compatible"
name = "mock-chat"
base_url = "http://127.0.0.1:18888/v1"
api_key_env = ""
context_window = 131072
supports_vision = false

[memory]
enabled = false
```

**就绪判据**（两条都满足才算可用；`REPO` 为仓库根，`jackagent` 用仓库 venv 的可执行文件——editable 安装，任意 cwd 可调）：

```bash
curl -sf http://127.0.0.1:18888/health                                    # 输出 ok
HOME="$HOME_DIR" "$REPO/.venv/bin/jackagent" --version                    # 打印版本号
```

**所有 drive 统一形状**（工作区 + HOME 缺一不可；不要用 `uv run`——沙箱 HOME 会让 uv 重建缓存）：

```bash
cd "$WORKSPACE" && HOME="$HOME_DIR" "$REPO/.venv/bin/jackagent" <args> >"$ARTIFACTS/名字.stdout" 2>"$ARTIFACTS/名字.stderr"; echo $?
```

## Doctor

```bash
cd "$WORKSPACE" && HOME="$HOME_DIR" uv run jackagent doctor
```

doctor 是信息性体检，但**退出码反映有无 FAIL 项**（有 FAIL 即 1）。**验证环境下的预期**：Python、配置加载、git 通过；模型连通性指向 mock 应通过；`api_key_env = ""` 时不检查 key（显示"无需 API Key"）；`[memory] enabled = false` 时记忆项跳过；**模型工具调用项预期 FAIL**（本 mock 不返回 tool_calls），因此 doctor 退出码为 1，属预期；`officecli` 与 headless 浏览器取决于本机是否安装，有无都不算验证问题。不要把 doctor 全绿当验证门槛，按项核对预期即可。

**注意**：doctor 的连通性与工具调用探测会**消耗 mock 回复序号（实测 2 条）**——doctor 之后做需要精确回复文本的 drive，先 `cat "$MOCK_LOG"` 对齐计数，或重启 mock。

## Drive

稳定句柄（写断言用这些，不要用坐标或行号）：

| 句柄 | 位置 | 内容 |
|---|---|---|
| banner 标识 | REPL 启动 stdout | `jackAgent 交互式会话 · v` 和 `输入 /help 查看命令，/exit 退出` |
| 状态行 | REPL 启动 stdout | `审批策略：<policy> ｜ 项目配置：<label>` |
| REPL 提示符 | **stderr**（plain 模式） | `jackagent (mock-chat)> ` |
| REPL 退出确认 | 进程结束 | `/exit` 后进程以 0 退出 |
| JSONL 事件 | `--output-format json` 时的 stdout | 每行一个 JSON 事件；核心断言：出现 assistant 文本与轮次结束事件 |
| 会话文件 | `$HOME_DIR/.jackagent/sessions/` 下最新 `.jsonl` | 含本轮 user/assistant 记录 |
| mock 请求日志 | `$MOCK_LOG` 每行一个请求体 | `messages` 数组含用户消息——证明对话真的发给了模型 |

三种驱动方式（示例里 `…` 为统一形状的前缀 `cd "$WORKSPACE" && HOME="$HOME_DIR"`，可执行文件为 `"$REPO/.venv/bin/jackagent"`）：

```bash
# 1) 一次性对话（JSONL 事件流，人读信息走 stderr）
… jackagent "你好" --output-format json

# 2) REPL 管道驱动（prompt 在 stderr，命令以 / 开头）
… sh -c 'printf "/help\n/tools\n/exit\n" | "$REPO/.venv/bin/jackagent"'

# 3) 会话恢复
… jackagent --continue
```

## Evidence

证据写入 `$ARTIFACTS`（该目录在清理之后必须仍然存在）。每个证明包含：

1. **命令与退出码**：完整命令行 + stdout + stderr 三个文件。
2. **动作与结果态**：不只截最终画面——JSONL 事件流里的 assistant 文本 + 会话 JSONL 落盘 + mock 请求日志三处互相印证。
3. **副作用二次查看**：宣称"会话已保存"就真的去 `$HOME_DIR/.jackagent/sessions/` 读文件；宣称"发了对话"就真的去 `$MOCK_LOG` 读请求体。
4. mock 只替代 LLM API 这一个生产边界；其余路径（审批、会话、事件流、配置加载）全部是真实代码。不许为了通过验证而修改源码或配置语义。

## Cleanup

只清理本次运行启动的东西：

```bash
kill "$(cat "$ARTIFACTS/mock.pid")"        # 只杀自己记录的 PID，禁止按进程名杀
rm -rf "$ROOT"                              # 沙箱整体删除（HOME + 工作区）
ls "$ARTIFACTS"                             # 确认证据仍在
```

验证失败的迭代也要执行 cleanup，不留孤儿 mock 进程和端口占用。

## Helpers

`helpers/mock_model.py`：OpenAI 兼容 SSE mock，按请求序号返回预设回复，完整请求体落日志。

```bash
python3 .claude/skills/verify-jackagent/helpers/mock_model.py 18888 "$MOCK_LOG" "回复一" "回复二" &
```

## Gotchas

- **REPL 提示符在 stderr**（plain 模式），断言 prompt 时别盯 stdout。
- stdin 非 TTY + `ask` 策略 + 写操作 = 报错退出（fail-closed）。要验证审批 UI 本身需要 PTY 交互，管道驱动测不到。
- prompt_toolkit 渲染（补全、多行输入框）只在 TTY 下生效；需要验证渲染层时用 PTY 抓屏（`pty` + `pyte`，pyte 需临时安装进验证环境，不进项目依赖）。
- mock 按请求**序号**出回复：多轮验证时回复顺序就是请求顺序，重跑一个 drive 前要重启 mock 或把回复序列设计成可重复（耗尽后重复最后一条）。
- `--output-format json` 下人读信息走 stderr，两个流都要留证。
- 项目级 `.jackagent/config.toml` 需要信任确认；验证一律用全局 `$HOME` 配置，避开信任流程。
- Hindsight 若恰好在 localhost:8888 运行而验证配置没关 `[memory]`，每轮会真实 recall/retain 共享 bank——默认配置必须 `enabled = false`。
