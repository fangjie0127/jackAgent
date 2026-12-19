# 15: 用户自定义 Skills

**What to build:** 接入 deepagents 按需加载的 Skills 机制：用户可在 `~/.jackagent/skills/` 下以 SKILL.md 目录定义自定义 Skill，由 Agent 按需加载；文档说明自定义 Skill 与内置 Mode / Skill 提示词包的关系与优先级；Skill 加载失败只告警不影响主流程。

**Blocked by:** 08 Mode 与 Coding Skill

**Status:** ready-for-agent

- [ ] 用户在 `~/.jackagent/skills/` 放置自定义 Skill 后可被按需加载并影响行为
- [ ] 与 Mode 内置 Skill 的关系与优先级在文档中说明
- [ ] 无效 Skill 目录给出告警且不影响对话
