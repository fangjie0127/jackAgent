# 08: Mode 与 Coding Skill

**What to build:** Mode 作为 Skill 提示词选择器：支持 `--mode code|office|auto` 与 REPL `/mode`，auto 用本地关键词规则判定，不额外调用模型；内置 coding 与 general Skill 提示词包注入系统提示词；Mode 不限制任何 Tool；完成 coding 端到端闭环：在示例仓库中定位 bug、修改代码、运行测试并说明改动。

**Blocked by:** 06 run_shell 与输出截断/落盘

**Status:** ready-for-agent

- [ ] `--mode` 与 `/mode` 切换生效，auto 能按关键词选择 Skill
- [ ] Mode 切换不改变可用 Tool 集合
- [ ] 示例仓库完成「定位 bug → 修改代码 → 跑测试 → 说明改动」，写操作与命令执行均按 Approval Policy 审批
- [ ] 系统提示词默认中文，工具名、命令、配置键保持英文
