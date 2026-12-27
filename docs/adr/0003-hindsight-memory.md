# 用 Hindsight 作为长期记忆后端

选择 Hindsight（`hindsightai/hindsight`，MIT）作为 jackAgent 的跨会话长期记忆层：本地自托管服务（默认 `http://localhost:8888`，Docker 或裸机），通过 `hindsight-client` 与 `hindsight-langgraph` 接入，每个 Workspace 对应一个 memory bank，提供自动 recall/retain 与模型可调用的 `hindsight_retain/recall/reflect` 工具。原因是它在开源方案中记忆模型最完整（world facts / experiences / observations / mental models，四路检索 + rerank）、原生支持 MCP 与 LangGraph/LangChain、支持 DeepSeek 等 25+ LLM provider、可完全本地部署且有 Memory Defense 扫描；相比之下 Mem0 更轻但偏通用记忆层、默认依赖 OpenAI embedding，且最强 benchmark 来自托管平台。

## Considered Options

- **Mem0**（`mem0ai/mem0`，Apache-2.0）：库模式更轻、易嵌入，多信号检索；但默认 LLM/embedding 依赖 OpenAI，OSS 与托管平台能力有差距，且缺少 agent 原生的 bank/MCP/reflect 抽象。
- **只用 deepagents 内置 memory / StoreBackend + `JACKAGENT.md`**：零外部依赖、简单透明，但没有自动事实提取、跨会话语义检索与记忆巩固；`JACKAGENT.md` 仍保留用于项目指令。
- **本地 SQLite/JSONL 自研记忆**：可控但需要自己实现提取、检索、去重、巩固，投入产出比低。

## Consequences

- 需要运行一个本地 Hindsight 服务（Docker 推荐；Hindsight 自身需要 LLM key，默认复用 DeepSeek 配置）；MVP 不管理服务生命周期，`doctor` 检查可达性，不可达时记忆功能优雅降级。
- 依赖 `hindsight-client` 与 `hindsight-langgraph`（复用已有的 langchain-core/langgraph）。
- 初始集成按 bank 隔离，默认每个 Workspace 一个 bank；自动 recall 会把记忆内容注入上下文，必须标记为不可信来源；初始自动 retain 仅保留用户消息并先做密钥脱敏。
- 异步 retain 依赖服务端持续运行，因此默认使用常驻服务而非进程内嵌入模式。
- Hindsight 只解决后端与检索能力；写入内容、身份边界、治理与防污染策略由 [ADR-0006](0006-memory-quality-and-lifecycle.md) 约束。
