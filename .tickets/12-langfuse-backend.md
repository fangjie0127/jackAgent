# 12: Langfuse 可选可观察后端

**What to build:** 在本地 trace 之外支持 `provider = "langfuse"` 的可选上报：作为可选 extra 安装 Langfuse SDK，凭证仅从环境变量读取（LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY / LANGFUSE_BASE_URL），`config show` 脱敏；通过 LangChain / LangGraph callback 或通用 OTLP 端点上报，`session_id = session.id`，metadata 带模型、模式、审批策略、Memory Bank；上报失败只告警并降级到本地 trace；`doctor` 增加 Langfuse 连通性检查；提示词仍由仓库管理不迁移；提供自托管 Langfuse（含 `TELEMETRY_ENABLED=false`）接入说明。

**Blocked by:** 11 本地 trace 与可观察性基础

**Status:** ready-for-agent

- [ ] 配置 `provider = "langfuse"` 且环境变量齐全时，自托管 Langfuse 面板可按 Session 查看 trace
- [ ] 未安装可选 extra 或上报失败时只告警，本地 trace 与对话不受影响
- [ ] 凭证仅从环境变量读取且 `config show` 脱敏
- [ ] `doctor` 按配置检查 Langfuse 连通性
- [ ] 文档给出自托管部署与 `TELEMETRY_ENABLED=false` 指引
