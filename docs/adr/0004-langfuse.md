# 用 Langfuse 作为可选的可观察后端

默认使用本地 trace JSONL（零依赖、离线可用），同时支持把 Langfuse 作为可选的、自托管优先的可观察后端，通过 LangChain/LangGraph callback handler 上报，计划在 M4 实现。选择原因：Langfuse 基于 OpenTelemetry，提供 traces/sessions、延迟与成本、评测与 prompt 管理等能力，官方支持 LangChain/LangGraph callback，采用 MIT 许可（`ee/` 目录除外）且可完全本地自托管，符合本地优先与隐私要求；但不设为默认依赖，避免把 Postgres + ClickHouse + Redis + MinIO 的运维负担强加给每个 CLI 用户。

## Considered Options

- **只用本地 trace JSONL**：零依赖、简单、可审计；但没有可视化面板、成本聚合与评测能力，需要时再升级。
- **LangSmith**：与 deepagents/LangChain 生态最接近，但偏商业云、隐私不友好，默认不启用（不设 `LANGCHAIN_TRACING_V2` / `LANGSMITH_API_KEY`）。
- **Langfuse Cloud**：免运维，但不符合默认本地自托管的取向；未来可作为可选，不默认使用。
- **Phoenix 等其他 OTel 方案**：Langfuse 基于 OpenTelemetry，后续可作为可选后端替换，不绑定单一后端。

## Consequences

- 默认 `[observability] provider = "local"`，不安装 `langfuse` 可选 extra 时零影响；`provider = "none"` 可完全关闭，`--no-trace` 可单次关闭。
- trace 可能包含 prompt、文件内容、命令输出等敏感信息：落盘/上报前统一经 `security/redact.py` 脱敏，`capture_tool_io = false` 可只记元数据；Langfuse 凭证只从环境变量读取（`LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_BASE_URL`）。
- 自托管 Langfuse 需设置 `TELEMETRY_ENABLED=false`（默认向 PostHog 上报基础使用统计，不含 trace/prompt 内容）。
- 提示词与 `skills/*.md` 仍由仓库和 git 管理，不迁移到 Langfuse Prompt Management；Datasets / LLM-as-judge 评测留到 M5 按需接入。
- deepagents/LangGraph 的 callback 透传（含中间件与子 Agent 嵌套）需在 M4 实测；必要时改用 OTel/自定义 instrumentation，上报失败只告警并降级到本地 trace，不影响主流程。
- 自托管 Langfuse 组件较多（Postgres、ClickHouse、Redis、MinIO），按需部署，文档提供 Docker Compose 接入说明。
