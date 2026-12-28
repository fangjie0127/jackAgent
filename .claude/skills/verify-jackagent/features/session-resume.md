# 会话恢复

`--continue` 恢复当前工作区最近一次会话，`--resume <session_id>` 恢复指定会话；恢复后的新一轮对话带着历史上下文发给模型。

## Sub-features

- `resume-continue` 同工作区内第二次运行 `--continue` 时，请求的 `messages` 含第一轮的 user 与 assistant 消息。
- `resume-list` `/sessions`（REPL）或会话目录列表能给出可恢复的 session id。
- `resume-id` `--resume <id>` 精确恢复指定会话（同一恢复语义）。

## How to get to it (user POV)

- 终端运行 `jackagent --continue`。
- 终端运行 `jackagent --resume <session_id>`。
- REPL 内运行 `/sessions` 查看会话列表。

## Driving it with verify-jackagent

Preconditions:

- 沙箱与 mock 就绪；mock 至少两条回复（第一轮消耗第一条，恢复轮消耗第二条）。
- 工作区内已有一轮会话（先按 features/one-shot.md 跑一次人类可读 drive）。

- **恢复并核对上下文延续.** 运行 `cd "$WORKSPACE" && HOME="$HOME_DIR" "$REPO/.venv/bin/jackagent" --continue "我刚才说了什么？" --output-format json >"$ARTIFACTS/resume-continue.stdout" 2>"$ARTIFACTS/resume-continue.stderr"; echo $? > "$ARTIFACTS/resume-continue.code"`。stdout 事件流含第二条回复文本。
- **上下文确实延续（二次查看）.** 运行 `tail -1 "$MOCK_LOG"`。该请求 `messages` 数组**不止**新 user 消息：包含第一轮的 user 文本与 assistant 回复（role/content 对）——这是本 feature 的核心证明。
- **会话列表.** 运行 `printf "/sessions\n/exit\n" | … "$REPO/.venv/bin/jackagent"`（形状见 features/repl-session.md）。stdout 列出至少一个 session id。
- **按 id 恢复.** 取上一步输出的 id，运行 `"$REPO/.venv/bin/jackagent" --resume <id> "/exit"`（或用 REPL `/resume`，以 `/help` 为准）。进程正常退出，无恢复错误。
- **Proof.** `$ARTIFACTS/resume-*` 文件 + mock 日志中该条多轮 `messages` 请求的截取（`jq` 或直接保存该行）。

## Gotchas

- `--continue` 按**工作区 cwd + HOME** 定位会话：换任何一个都会得到"无会话"或另一套会话，务必在同一沙箱内完成两步。
- 恢复轮消耗 mock 回复序号 2；若中间跑过 doctor 或多轮 REPL，先对齐 `$MOCK_LOG` 行数再断言回复文本。
- `--resume` 的 id 是完整 session id；REPL 列表若截断显示，以会话 JSONL 文件名里的完整 id 为准。
- mock 不会引用上下文生成文本，"恢复是否生效"只能靠请求 `messages` 的内容证明，不能靠回复文本本身。
