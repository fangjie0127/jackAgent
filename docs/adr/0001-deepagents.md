# 基于 deepagents 构建 Agent 核心

选择 deepagents（LangChain 的 agent harness，构建在 LangGraph + LangChain `create_agent` 之上）作为 jackAgent 的 Agent 核心，因为它在标准工具调用循环之外直接提供了 jackAgent 路线图中大量需要的能力：内置文件系统工具与路径权限、上下文摘要与工具输出 offload、子 Agent（`task`）、todo（`TodoListMiddleware`）、按需加载的 Skills、HITL 审批（`interrupt_on` + LangGraph interrupts，支持 approve/edit/reject），以及 MCP 接入；MIT 许可，模型无关（通过 LangChain chat models 接 DeepSeek 等）。代价是引入较重的 LangChain/LangGraph 依赖栈与 opinionated 中间件，因此把框架依赖收口在 `core/agent.py`、`core/runner.py`、`core/model.py`、`core/middleware.py`。

## Considered Options

- **OpenAI Agents SDK**（v0.2 曾选用）：更轻量、抽象层少，`needs_approval` + `RunState` 满足 HITL；但文件系统工具、子 Agent、Skills、上下文摘要/offload 都需要自建，而这些是 jackAgent 路线图（尤其 M4）的核心能力。最终放弃。
- **LangGraph 直接使用**：图状态机与持久化强，但 CLI agent 主循环是线性的，样板代码多；deepagents 已在它之上封装好所需中间件。
- **PydanticAI**：类型安全、模型无关，但生态与文档不如 LangChain 栈丰富。
- **Agno**：全栈方案（带 AgentOS），偏重、抽象层多。
- **Goose oi-kit**：与 Goose 生态绑定，社区案例少。

## Consequences

- 依赖包含 `langchain`、`langchain-core`、`langchain-anthropic`、`langchain-google-genai`、`langgraph`、`langsmith`、`wcmatch`；默认关闭 LangSmith 上报，不要求 `LANGSMITH_API_KEY`。
- `FilesystemMiddleware` 不可通过 `excluded_middleware` 移除，只能通过 backend、`permissions`、工具 allowlist 与 `HarnessProfile.excluded_tools` 定制。
- HITL 依赖 LangGraph checkpointer（按 `thread_id = session_id`）；审批中断的恢复在进程内完成，跨进程恢复靠 Session JSONL 重建历史。
- 模型接入改用 LangChain chat models：默认 `ChatOpenAI` 指向 DeepSeek 的 OpenAI 兼容端点，`langchain-litellm` 为可选 extra。
- deepagents 迭代较快（0.7.x 频繁小版本），升级需回归测试；框架调用收口在 `core/` 四个文件。
