# 14: Subagent 启用（explore / office-worker）

**What to build:** 启用 deepagents 的 Subagent 能力（task 工具）：配置只读的 explore（在代码库中搜索定位，限制上下文占用）与 office-worker（执行多步骤文档生成 / 修改）；主 Agent 可委派任务并拿回最终结果；Subagent 继承 Workspace 边界与 Approval Policy；MVP 中隐藏的 task 工具在此开放；`jackagent tools` 体现 subagent 分组。

**Blocked by:** 06 run_shell 与输出截断/落盘、10 Office 写入、视觉自查与 Office Skill

**Status:** ready-for-agent

- [ ] 主 Agent 可调用 explore 完成代码搜索定位并返回结论
- [ ] 主 Agent 可调用 office-worker 完成多步骤文档任务
- [ ] Subagent 的文件访问与审批策略与主 Agent 一致
- [ ] 嵌套调用在 Event 流中可见且不破坏 stdout JSONL 契约
