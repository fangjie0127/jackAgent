# jackAgent 验证地图

本目录是验证 jackAgent 用户可见行为的维护源。驱动前先读本索引，再按对应 feature 文件的配方执行。

## 基线前置条件

- 按 SKILL.md 的 Launch 建立沙箱：独立 `HOME`、独立工作区 cwd、mock 模型（18888 端口）、`$ARTIFACTS` 证据目录。
- 验证配置写入 `$HOME_DIR/.jackagent/config.toml`：`openai_compatible` 指向 mock，`[memory] enabled = false`。
- `curl -sf http://127.0.0.1:18888/health` 输出 ok，`jackagent --version` 可用。
- 只驱动本次验证运行自己建立的实例。

## 驱动约定

- 所有命令按 SKILL.md 的统一形状执行：`cd "$WORKSPACE" && HOME="$HOME_DIR" "$REPO/.venv/bin/jackagent" …`，stdout/stderr 分开落证。
- 断言只用稳定句柄（banner 文案、提示符字符串、JSONL 事件、文件路径），不用行号或坐标。
- 把命令视为字面量，引号与参数原样保留。
- mock 位于 LLM API 生产边界；其余一律走真实代码。
- 每个证明 = 命令 + 退出码 + stdout + stderr + 至少一处副作用二次查看（会话文件 / mock 请求日志 / trace）。

## 证明与跳过报告

- 记录 feature ID 与使用的入口。
- 不可达路径报告"尝试过的命令 + 未满足的前置条件"。
- 不把经另一条路径的跳过报告为已验证。

## Features

- [一次性对话](./one-shot.md)：`jackagent "文本"` 单轮执行、JSONL 事件流、会话落盘。
- [REPL 交互会话](./repl-session.md)：banner、斜杠命令、管道驱动、退出。
- [doctor 体检](./doctor.md)：体检项在验证环境下的预期结果。
- [会话恢复](./session-resume.md)：`--continue` / `--resume` 延续上下文。
- [记忆降级](./memory-degradation.md)：Hindsight 不可达时优雅降级与 `--no-memory`。
