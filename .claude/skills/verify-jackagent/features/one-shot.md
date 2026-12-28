# 一次性对话

一次性对话让用户在一条命令里得到模型回答并自动退出；会话被保存，可供后续恢复。

## Sub-features

- `onshot-run` 接受位置参数文本，流式输出回答后退出，退出码 0。
- `onshot-json` 以 `--output-format json` 在 stdout 输出 JSONL 事件流，人读信息走 stderr。
- `onshot-persist` 会话 JSONL 落盘到 `$HOME_DIR/.jackagent/sessions/`。
- `onshot-request` mock 请求日志里出现包含用户消息的 `messages` 数组。

## How to get to it (user POV)

- 终端运行 `jackagent "任意文本"`。
- 终端运行 `jackagent "任意文本" --output-format json`。

## Driving it with verify-jackagent

Preconditions:

- 沙箱与 mock 按 SKILL.md Launch 就绪。
- mock 至少配置了一条回复（本 feature 用第一条"模拟回复一：已收到你的请求。"）。

- **人类可读执行.** 运行 `cd "$WORKSPACE" && HOME="$HOME_DIR" "$REPO/.venv/bin/jackagent" "你好，请自我介绍" >"$ARTIFACTS/onshot-human.stdout" 2>"$ARTIFACTS/onshot-human.stderr"; echo $? > "$ARTIFACTS/onshot-human.code"`。stdout 含 `模拟回复一：已收到你的请求。`，退出码文件内容为 `0`。
- **JSONL 事件流.** 运行 `cd "$WORKSPACE" && HOME="$HOME_DIR" "$REPO/.venv/bin/jackagent" "你好，请自我介绍" --output-format json >"$ARTIFACTS/onshot-json.stdout" 2>"$ARTIFACTS/onshot-json.stderr"; echo $? > "$ARTIFACTS/onshot-json.code"`。stdout 每行是合法 JSON；其中存在含 assistant 文本 `模拟回复一：已收到你的请求。` 的事件与轮次结束事件；stderr 不含 JSON 事件。
- **会话落盘.** 运行 `ls -t "$HOME_DIR/.jackagent/sessions/" | head -1` 与 `cat` 该 `.jsonl`。文件存在，且内容同时含用户消息 `你好，请自我介绍` 与 assistant 文本。
- **请求确实发出.** 运行 `cat "$MOCK_LOG"`。至少两行请求体（两次 drive 各一），每行 `messages` 数组末尾的 user 内容为当次输入文本。
- **Proof.** `$ARTIFACTS` 下保留 onshot-* 全部文件；三处证据（stdout 事件 / 会话文件 / mock 日志）中的用户消息文本一致。

## Gotchas

- **doctor 或其它探测先跑过的话，回复序号已后移**（实测 doctor 探测消耗 2 条）：断言回复文本前先 `cat "$MOCK_LOG"` 对齐计数，或重启 mock。
- mock 按请求序号出回复：本 feature 连跑两次 drive 会消耗两条回复，重跑前重启 mock 或调整回复序列。
- `--output-format json` 下进度与人读信息在 stderr；只断言 stdout 会导致假阳性。
- 工作区为空目录即可，不需要 git 仓库；但 `HOME` 必须指向沙箱，否则会读写真实 `~/.jackagent`。
