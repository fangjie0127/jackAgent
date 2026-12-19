# 04: Approval Policy 与 HITL 审批闭环

**What to build:** 建立 Tool 注册表（分组、Risk Level、启用状态）与 Approval Policy 策略矩阵（auto / ask / readonly），基于 deepagents HITL 实现审批中断与恢复：ask 下 write / exec / network 的 ToolCall 中断并展示摘要，用户可选允许、拒绝、允许并记住；Remembered Approval 仅在当前 Session 有效（write 按 Tool 名、exec 按命令首 token，命中危险命令规则永不可记住）；拒绝以结构化工具错误返回模型继续，连续 3 次拒绝自动停止并询问用户；非 TTY 且策略为 ask 时遇到需审批调用立即失败并提示改用 readonly / auto；readonly 策略只注册只读 Tool；hindsight_retain 作为 write 类 Tool 接入审批；`jackagent tools` 展示分组、Tool、Risk Level 与启用状态。

**Blocked by:** 02 最小对话闭环与 Session 持久化、03 长期记忆（Hindsight）

**Status:** ready-for-agent

- [ ] ask 模式下 write 类 ToolCall 触发中断，允许 / 拒绝 / 记住均按预期生效；记住后同 Session 同类调用不再中断
- [ ] 拒绝后模型收到结构化拒绝说明并继续；连续 3 次拒绝自动停止并询问用户
- [ ] 非 TTY 下 ask 遇到需审批调用立即返回明确错误并提示替代策略，不静默降级
- [ ] readonly 策略下只注册只读 Tool，写 / 执行类 Tool 不可见
- [ ] 危险命令命中时在 ask 下高风险提示且不可记住；`hindsight_retain` 在 ask 下展示待写入内容并审批
- [ ] `jackagent tools` 输出与配置一致
