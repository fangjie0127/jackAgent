# 13: MCP 客户端与管理

**What to build:** 配置驱动的通用 MCP 客户端：支持 stdio 与 streamable HTTP 两种 transport，将 MCP server 暴露的 Tool 纳入 Tool 注册表并赋予分组与 Risk Level，写 / 执行类调用按 Approval Policy 审批；配置中可声明多个 server 的启动参数；以 Hindsight MCP 端点作为接入示例；`doctor` 检查已配置 MCP server 可用性。

**Blocked by:** 04 Approval Policy 与 HITL 审批闭环

**Status:** ready-for-agent

- [ ] 配置并接入至少 1 个第三方 MCP server，其 Tool 可被 Agent 调用
- [ ] 支持 stdio 与 streamable HTTP transport
- [ ] MCP Tool 的 Risk Level 与 Approval Policy 生效
- [ ] Hindsight MCP 端点可作为示例配置接入
- [ ] server 不可用时给出明确告警，不影响其他能力
