# REPL 交互会话

REPL 让用户进入持续会话：启动横幅、斜杠命令、逐轮对话，`/exit` 退出。stdin 非 TTY 时进入 plain 模式（提示符写 stderr、逐行读 stdin），这正是管道驱动的依据。

## Sub-features

- `repl-banner` 启动即打印 banner（`jackAgent 交互式会话 · v`）与状态行（`审批策略：… ｜ 项目配置：…`）。
- `repl-help` `/help` 列出可用命令。
- `repl-tools` `/tools` 列出当前注册的工具。
- `repl-turn` 输入自然语言文本走一轮真实对话并流式渲染回答。
- `repl-exit` `/exit` 后进程以退出码 0 结束。

## How to get to it (user POV)

- 终端运行 `jackagent`（交互 TTY，带补全渲染）。
- 脚本/管道运行 `printf '…\n' | jackagent`（plain 模式）。

## Driving it with verify-jackagent

Preconditions:

- 沙箱与 mock 就绪；mock 回复序列未耗尽（REPL 一轮对话消耗一条回复）。

- **启动与横幅.** 运行 `cd "$WORKSPACE" && HOME="$HOME_DIR" sh -c 'printf "/exit\n" | "$REPO/.venv/bin/jackagent"' >"$ARTIFACTS/repl-start.stdout" 2>"$ARTIFACTS/repl-start.stderr"; echo $? > "$ARTIFACTS/repl-start.code"`。stdout 含 `jackAgent 交互式会话 · v`、模型行（含 `审批` 字样）与独立的 `项目配置` 行，stderr 含提示符 `jackagent (mock-chat)> `，退出码为 `0`。
- **help 命令.** 运行 `printf "/help\n/exit\n" | … "$REPO/.venv/bin/jackagent"`（形状同上，产物前缀 repl-help）。stdout 含 `/exit` 与 `/help` 的帮助条目（`HELP` 文本块）。
- **tools 命令.** 运行 `printf "/tools\n/exit\n" | … "$REPO/.venv/bin/jackagent"`（产物前缀 repl-tools）。stdout 列出工具名（含 `read_file`、`write_file` 等；memory 关闭时无 `hindsight_*`）。
- **对话一轮.** 运行 `printf "你好\n/exit\n" | … "$REPO/.venv/bin/jackagent"`（产物前缀 repl-turn）。stdout 在 banner 之后含 `模拟回复` 字样；`cat "$MOCK_LOG"` 末行 `messages` 含 `你好`。
- **Proof.** 合并查看四个产物文件与 mock 日志：横幅、命令输出、回答、退出码齐备。

## Gotchas

- **提示符在 stderr**：plain 模式下 `jackagent (mock-chat)> ` 不出现在 stdout。
- REPL 每轮对话消耗一条 mock 回复；多个 drive 串联时按序计数，必要时重启 mock。
- 要验证 prompt_toolkit 的渲染层（多行输入框、补全），管道驱动测不到——需要 PTY + pyte 抓屏，pyte 临时装进验证环境，不进项目依赖。
- 空 stdin（如 `</dev/null`）等价于立即 EOF，REPL 打完 banner 直接退出，退出码 0，可作为最小冒烟。
