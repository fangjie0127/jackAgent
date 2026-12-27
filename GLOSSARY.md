# jackAgent

一个通用型 CLI Agent 的领域词汇表：同一套核心同时处理 coding 与办公任务。

## Language

**Agent**:
按用户意图自主决定是否调用 **Tool**、直至给出最终回答的执行主体。

**Subagent**:
由主 **Agent** 委派、拥有独立上下文并只返回最终结果的子执行体。
_Avoid_: 子助手、子代理

**Session**:
一段可恢复的对话上下文，包含多个 **Turn** 的完整历史。
_Avoid_: 对话、聊天记录

**Memory**:
跨 **Session** 保留的可复用事实与偏好，由 Hindsight 管理，按 **Memory Bank** 隔离。
_Avoid_: 历史、上下文

**Memory Bank**:
一个隔离的长期记忆库，jackAgent 按 **Project Identity** 或 **Workspace** 确定归属。
_Avoid_: 记忆库、知识库

**Memory Candidate**:
一次对话中可能值得保留的原始信息，进入 **Memory** 前必须经过取舍、提炼和脱敏。
_Avoid_: 原始记忆、聊天记录

**Durable Fact**:
值得跨 **Session** 复用的原子事实或偏好，是写入 **Memory** 的单位。
_Avoid_: 事实条目、长期日志

**Project Identity**:
一个项目的稳定身份，使 **Memory Bank** 在项目移动或克隆后仍指向同一个记忆归属。
_Avoid_: 项目名、仓库路径

**Memory Provenance**:
一条 **Memory** 的来源与信任边界标记，用于决定它能否被引用以及怎样被引用。
_Avoid_: 标签、元数据

**Memory Governance**:
查看、修正、删除和清空 **Memory Bank** 的控制能力。
_Avoid_: 记忆管理、记忆维护

**Turn**:
从一次用户输入开始，到 **Agent** 给出最终回答为止的完整过程。

**Workspace**:
文件工具允许访问的目录边界集合，由会话启动时的工作目录与额外授权目录组成。
_Avoid_: 项目目录、沙箱根

**Skill**:
一组描述某类任务做事方式的领域指令包，分为内置的 **Mode Skill** 与用户自定义的 **Custom Skill**。
_Avoid_: 插件、技能包

**Mode Skill**:
由 **Mode** 选中的内置 Skill 提示词包（coding、office、general），始终注入系统提示词，是当前模式的基础工作流。
_Avoid_: 内置技能

**Custom Skill**:
用户放在 `~/.jackagent/skills/<name>/SKILL.md` 的自定义 Skill，列在主 Agent 与子 Agent 的系统提示词中并按需读取，是 **Mode Skill** 的补充而不替换它。
_Avoid_: 外部技能、插件

**Mode**:
当前选定的 **Mode Skill**，只影响提示词，不限制可用的 **Tool**。
_Avoid_: 工具白名单、角色

**Tool**:
**Agent** 可以调用的一个具名能力，具有固定的参数结构与一个 **Risk Level**。
_Avoid_: 函数、命令

**ToolCall**:
**Agent** 请求执行一次 **Tool** 的具体调用。

**Risk Level**:
一次 **Tool** 调用的固有风险分级：readonly、write、exec、network。

**Approval Policy**:
决定哪些 **Risk Level** 需要用户审批的会话级策略：auto、ask、readonly。
_Avoid_: 权限模式

**Approval**:
用户对一次 **ToolCall** 做出的允许或拒绝决定。
_Avoid_: 授权、确认

**Remembered Approval**:
用户在一次 **Approval** 中选择记住后，本 **Session** 内对同类 **ToolCall** 的预批准：write 类按 **Tool** 名匹配，exec 类按命令首 token 匹配；命中危险命令规则的调用永远不可被记住。
_Avoid_: 白名单、永久授权

**Event**:
运行过程中产出的统一结构化记录，供界面与机器可读输出共同消费。
