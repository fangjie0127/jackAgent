# 11: 本地 trace 与可观察性基础

**What to build:** 默认本地 trace JSONL（零依赖、离线）：按 span 记录 session / turn / model_call / tool_call / memory / compaction / approval 的耗时、token、模型、模式、审批策略、Memory Bank、审批决定与成功状态；落盘前统一经密钥脱敏；`capture_tool_io = false` 时只记元数据不记工具参数与输出正文；`--no-trace` 单次关闭、`provider = "none"` 全局关闭；trace 写入失败只告警不阻断对话；提供本地 token、耗时与费用统计展示；trace 文件随 `sessions delete` 清理。

**Blocked by:** 06 run_shell 与输出截断/落盘、07 上下文压缩与项目指令

**Status:** ready-for-agent

- [ ] 每次 Turn 可在本地 trace 中查到 model_call / tool_call / approval / memory / compaction 的耗时与 token
- [ ] `capture_tool_io = false` 时不出现工具参数与输出正文；脱敏开启时敏感值不落盘
- [ ] `--no-trace` 与 `provider = "none"` 均不产生 trace 文件；写入失败不影响主流程
- [ ] 可查看本地汇总的 token 与耗时统计
- [ ] `sessions delete` 清理对应 trace 文件
