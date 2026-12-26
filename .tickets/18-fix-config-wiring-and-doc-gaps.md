# 18: 修复配置未接线与文档/实现不一致

**What to build:** 修复功能检查中发现的配置项未生效、文档与实现不一致问题：让 `agent.max_turns`、`tools.read_file_max_lines`、`observability.otlp_endpoint`、`[ui]` 配置项与文档承诺一致（实现或明确移除）；补齐实现计划中的 REPL `/tools` 命令；让自定义 Skill 的 `name` 与目录名一致性校验与 README 一致；统一 `jackagent tools` 对 memory 工具可用性的判断；为 `litellm` provider 补齐限流退避重试。

**Blocked by:** 17 M4 文档与安装体验

**Status:** ready-for-agent

- [ ] `agent.max_turns` 真正限制单次会话轮数，或从配置/文档中移除
- [ ] `tools.read_file_max_lines` 接入 `read_file` 实际行为，或从配置/文档中移除
- [ ] `observability.otlp_endpoint` 接入 OTLP 上报，或从配置/文档中移除
- [ ] `[ui]` 的 `theme` / `show_tool_calls` / `stream` 接入实际 UI 行为，或从配置/文档中移除
- [ ] REPL 支持 `/tools` 命令并展示工具分组、风险等级与启用状态，同步 README 与 `/help`
- [ ] 自定义 Skill 校验 `name` 与目录名一致，不一致时跳过并告警；补充对应单元测试
- [ ] `jackagent tools` 对 memory 工具启用状态的展示与运行时一致（Hindsight 不可达时体现未启用或给出说明）
- [ ] `litellm` provider 具备与 `openai` provider 一致的限流指数退避重试，并补充测试
- [ ] ruff、ruff format、mypy、pytest 全部通过
