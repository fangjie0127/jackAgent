# jackAgent

## What This Is

jackAgent 是一个本地优先的通用 CLI Agent，用于在 coding、办公和通用任务中按用户意图调用工具并完成多步工作。它将 Workspace 边界、审批策略、会话持久化、子 Agent、MCP、可观测性和 Hindsight 长期记忆整合进同一条可恢复的执行链路。

## Core Value

在保持用户授权、工作区边界和上下文可信度的前提下，把用户意图转化为可靠、可审计的多步执行结果。

## Requirements

### Validated

这些能力已经存在于当前代码库并通过单元测试覆盖：

- ✓ 本地 CLI 对话、Turn 执行、工具调用与会话恢复 — existing
- ✓ 文件系统工具与 Workspace 路径边界 — existing
- ✓ Shell 执行、危险命令防护与环境变量过滤 — existing
- ✓ Approval Policy、HITL 审批与 Remembered Approval — existing
- ✓ Office 文档读取、编辑、校验与渲染 — existing
- ✓ MCP client、工具注册与运行时生命周期管理 — existing
- ✓ Subagent 委派与独立上下文执行 — existing
- ✓ Web 搜索、网页抓取、图片查看与任务清单 — existing
- ✓ Session JSONL、trace、统计与 Langfuse 可观测性 — existing
- ✓ Hindsight 自动 recall / retain、memory 工具、status / search / doctor — existing
- ✓ 长期记忆默认保存提炼后的 **Durable Fact** — Phase 1
- ✓ 自动与模型触发的 retain 共用安全防护 — Phase 1
- ✓ Memory Bank 支持可信 **Project Identity** 与稳定归属 — Phase 2
- ✓ Memory 列表、搜索、逻辑删除和 Bank 清空治理能力 — Phase 3
- ✓ Recall 作为不可信上下文注入，携带 provenance 且不授权高风险工具 — Phase 3
- ✓ Doctor 分解式记忆诊断：连接、Bank 身份、Bank 状态、治理能力、降级五行，降级仅告警 — Phase 4
- ✓ Retain/Recall 审计指标：candidate/retained/discarded 计数与 provenance 可用性跨 Session JSONL 与 trace 对等 — Phase 4
- ✓ 既有 CLI 记忆行为向后兼容（`--no-memory`、memory status、memory search、doctor 词汇）— Phase 4
- ✓ CLI 行为级验收：记忆质量、secrets 防护、身份矩阵、治理操作与记忆污染防御（VAL-01..VAL-06）— Phase 4

### Active

*(none — 本里程碑（记忆治理闭环）已全部交付；新需求待下一个里程碑规划)*

### Out of Scope

- 替换 Hindsight 或新增第二个 Memory provider — 当前已有 ADR 选择 Hindsight，替换会扩大范围
- 团队级共享记忆、多用户权限和远端同步 — 先完成本地单人安全闭环
- 自动 TTL 清理或后台遗忘 — 删除必须显式、可审计、可确认
- 迁移或重写已有 raw memory — 先保证新写入路径正确，历史数据治理另行决策
- 图形界面 — 当前产品边界是 CLI Agent

## Context

jackAgent 的执行核心构建在 Python、LangChain、LangGraph 和 deepagents 之上，CLI 入口通过 Typer 组织，工具调用由 registry、approval policy、workspace boundary 和 session runtime 协调。长期记忆通过本地 Hindsight 服务提供 recall / reflect / retain，并按 Memory Bank 隔离。

长期记忆的质量与生命周期治理已完成主要闭环：默认写入使用提炼后的 Durable Fact，两条 retain 路径共享安全门槛，Bank 支持显式配置与可信 Project Identity，Recall 保持不可信 provenance 边界，治理命令支持列表、搜索、逻辑删除和显式清空。Phase 4 补齐了运行时可观测性与行为级验收：doctor 分解式诊断与 retain/recall 审计指标已上线，六项 VAL 验收测试在 CLI 边界证明记忆质量、secrets 防护、身份、治理与污染防御。本里程碑（记忆治理闭环）已全部交付并通过 UAT。

测试体系以 pytest 为主，集中使用真实文件系统、Typer CLI runner、`ScriptedChatModel` 和 `FakeHindsightClient` 等确定性替身。安全相关行为已有 shell、workspace、policy、redaction、env filter 等专门测试，这为记忆安全扩展提供了成熟先例。

## Constraints

- **安全**: Memory 写入必须默认脱敏，Recall 必须视为不可信上下文，且不能单独授权 write / exec / network 操作。
- **本地优先**: Hindsight 默认本地自托管；服务不可达时记忆功能降级，对话必须继续。
- **架构**: 沿用现有 LangChain / LangGraph / deepagents 核心与 tool registry 边界，不引入平行 Agent 框架。
- **数据最小化**: 长期记忆只保存可跨 Session 复用的原子事实；大段原始对话、工具输出和临时状态不进入默认 Memory。
- **可验证性**: 记忆质量必须在 CLI 应用边界上做行为级验收，而不是只验证 Hindsight API 调用成功。
- **可审计性**: recall、retain、删除、清空等记忆操作必须保留用户可检查的审计记录。

## Key Decisions

| Decision | Rationale | Outcome |
|----------|-----------|---------|
| 使用 deepagents 作为 Agent 核心 | 提供文件系统、审批、todo、subagent、skills 和 MCP 等既有能力，避免重复造 harness | ✓ Good |
| 使用 OfficeCLI 处理 Office 文档 | 面向 agent 的命令接口、结构化输出和跨平台渲染能力更适合当前 CLI 架构 | ✓ Good |
| 使用 Hindsight 作为长期记忆后端 | 本地部署、Memory Bank、recall / reflect / retain 抽象与 LangGraph 集成契合当前需求 | ✓ Good |
| Memory 只默认保存 Durable Fact | 降低原始对话噪声、secrets 风险和 recall 误注入率 | ✓ Good |
| Memory Bank 支持 Project Identity | 让项目移动或克隆后保持记忆归属稳定，同时保留显式配置优先级 | ✓ Good |
| Memory Governance 是必要能力 | 没有查看、删除和清空能力时，错误或恶意记忆会持续影响未来 Session | ✓ Good |
| 单条删除使用 Hindsight 逻辑失效 | provider 缺少原子物理删除；失效可避免 sibling cascade 并保留审计副本 | ✓ Good |
| CLI 是当前记忆验收主 seam | 直接验证用户可见行为，避免把测试耦合到内部实现细节 | ✓ Good |
| 保留计数只在 `plan_retention` 单点定义 | candidate/retained/discarded 在所有保留路径保持一致，计数漂移不可能发生（OBS-02） | ✓ Good |
| Session/trace 记忆指标采用增量字段演进 | 旧 JSONL 行以默认值加载，审计面演进不破坏历史会话与解析器 | ✓ Good |
| `diagnose()` 只做安全快照，降级仅告警 | 不做破坏性探测、不抛异常，不可达 Hindsight 不改变 doctor 退出语义（OBS-01） | ✓ Good |
| VAL-02 验收范围限定在 memory/backend/trace 审计面 | 会话转录按设计合法保存用户自输入文本；转录脱敏是独立的生产决策 | ✓ Good |

## Evolution

This document evolves at phase transitions and milestone boundaries.

**After each phase transition**:
1. Requirements invalidated? → Move to Out of Scope with reason
2. Requirements validated? → Move to Validated with phase reference
3. New requirements emerged? → Add to Active
4. Decisions to log? → Add to Key Decisions
5. "What This Is" still accurate? → Update if drifted

**After each milestone**:
1. Full review of all sections
2. Core Value check — still the right priority?
3. Audit Out of Scope — reasons still valid?
4. Update Context with current state

---
*Last updated: 2026-12-29 after Phase 4*
