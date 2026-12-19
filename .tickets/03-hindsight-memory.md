# 03: 长期记忆（Hindsight）

**What to build:** 接入本地自托管 Hindsight 作为跨 Session 的 Memory：按 Workspace 确定性派生 Memory Bank（或显式指定），每个 Turn 前自动 recall 并以「不可信来源」记忆块注入上下文，每个 Turn 后对用户消息脱敏并异步 retain；提供模型可调用的 hindsight_recall / hindsight_reflect 工具；Hindsight 不可达或出错时自动跳过并告警、不阻断主流程；支持 `--no-memory`、`memory status`、`memory search`、`doctor` 可达性检查；审计事件写入 Session JSONL。

**Blocked by:** 02 最小对话闭环与 Session 持久化

**Status:** ready-for-agent

- [ ] 新 Session 能通过自动 recall 记起旧 Session retain 的事实，记忆块明确标记为不可信来源
- [ ] 自动 retain 前完成密钥脱敏，仅保留用户消息，失败只记日志不阻断
- [ ] Hindsight 不可达时对话正常并给出告警，memory 工具不注册
- [ ] `--no-memory` 本次运行跳过 recall / retain；`memory status` 与 `memory search` 可用；`doctor` 报告连接与 Memory Bank 状态
- [ ] Session JSONL 含 memory_recall / memory_retain 审计事件
