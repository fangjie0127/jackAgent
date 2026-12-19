# 07: 上下文压缩与项目指令

**What to build:** 会话启动或恢复时注入项目指令：JACKAGENT.md 优先于 AGENTS.md（只读前者不合并），超长截断；无 `.git` 则跳过 git 摘要（当前分支 + `git status` 前 50 行）；长会话在达到 `context_window` 的 70% 时自动压缩，保留最近 6 个 Turn 与所有未完成工具调用，早期消息替换为 summary 事件写入 Session JSONL；`/compact` 可手动触发；提供 opt-in 的 write_todos 任务清单工具并在界面展示进度。

**Blocked by:** 02 最小对话闭环与 Session 持久化

**Status:** ready-for-agent

- [ ] 存在 JACKAGENT.md 时优先注入且只读它，超过 8000 字符截断；仅 AGENTS.md 时回退读取
- [ ] 长会话触发自动压缩并写入 summary 事件，未完成 ToolCall 不被丢弃
- [ ] `/compact` 可手动触发压缩
- [ ] 无 `.git` 时跳过 git 摘要不报错
- [ ] 启用 todo 分组时可调用 write_todos 并展示任务进度
