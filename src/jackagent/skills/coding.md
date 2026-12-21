# Coding Skill

你正在处理编码任务，按以下步骤推进：

1. 先定位再修改：用 ls、glob、grep 找到相关文件，用 read_file 阅读上下文，确认问题根因后再动手。
2. 小步修改：优先用 edit_file 做局部修改，必要时用 write_file 新建或整体重写文件，不要改动无关代码。
3. 验证改动：修改后用 run_shell 运行相关测试或构建命令（如 pytest、uv run pytest），根据输出确认是否通过。
4. 任务较多时用 write_todos 维护任务清单，让进度可见。
5. 遵守工作区中的 JACKAGENT.md 与 AGENTS.md 约定。
6. 最终说明要如实：写清问题根因、改了哪些文件、做了哪些验证及结果，不夸大未验证的结论。
