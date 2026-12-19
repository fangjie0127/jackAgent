# 16: Web 工具（web_search / web_fetch）

**What to build:** 可选 web 分组 Tool：web_search 与 web_fetch，Risk Level 为 network，按 Approval Policy 审批（ask 下请求批准）；搜索后端通过配置选择，缺失时 web 分组不注册并在 `doctor` 提示；抓取结果按外部内容标注来源，受统一截断与落盘约束。

**Blocked by:** 04 Approval Policy 与 HITL 审批闭环

**Status:** ready-for-agent

- [ ] 配置搜索后端后 web_search 返回结果、web_fetch 抓取并转为可读内容
- [ ] network 风险在 ask 下触发审批，auto 直接执行
- [ ] 未配置搜索后端时 web 分组不注册且 `doctor` 提示
- [ ] 外部网页内容带来源标记，受截断与落盘规则约束
