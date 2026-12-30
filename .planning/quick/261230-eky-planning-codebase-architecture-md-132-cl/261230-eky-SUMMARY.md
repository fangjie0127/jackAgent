---
phase: quick-261230-eky
plan: 01
subsystem: docs
tags: [cli, typer, documentation-drift, claude-md, codebase-mapping]

requires:
  - phase: quick-261229-qpe
    provides: e74c3c5 已把 .claude/CLAUDE.md 修正到实测命令面（本任务的逐字措辞基准）
provides:
  - .planning/codebase/ARCHITECTURE.md 两处 CLI 面文本与 .claude/CLAUDE.md 生成块基准逐字一致（CLAUDE.md 再生成不再回归旧叙事）
  - .planning/codebase/ 全目录 7 个 .md 对三类漂移标记（旧 CLI 子命令叙事 / 幽灵测试路径 / hypothesis 框架名）零残留
affects: [gsd-map-codebase, gsd-docs-update, CLAUDE.md regeneration]

tech-stack:
  added: []
  patterns:
    - "上游源文件同步：CLAUDE.md 架构块（source:ARCHITECTURE.md 标记）修正必须回写到 .planning/codebase/ 上游，否则再生成时漂移回归"

key-files:
  created: []
  modified:
    - .planning/codebase/ARCHITECTURE.md

key-decisions:
  - "Task 1 两处整行替换逐字取自 .claude/CLAUDE.md 第 157/212 行（e74c3c5 后基准），不自行改写；基准中的 cli.py:330（实测 328）按计划指令原样继承并登记为已知偏差"
  - "Task 2 为只读清扫且五类标记零残留、src/、tests/、.claude/CLAUDE.md 零变更，无新文件交付，故不产生第二个 commit（无内容可提交，不造空提交）"
  - "STRUCTURE.md:14/:105 与 CONCERNS.md:16 三处「子命令」措辞经核实为真（tools/stats/doctor + 三组子应用确为子命令），保留不动"

patterns-established:
  - "逐字基线校验：sed -n 'Np' 源文件 与 grep -F 基准文件 的输出做整行字节相等断言"

requirements-completed: []

actuals:
  tokens: 6000
  basis: touched
  tasks: 2
  commits: 1

commits: 1
plan_head_before: 56b744aee256344a9877b62e188e2d22d54a5855
plan_head_after: a010cfd

duration: 1min
completed: 2026-12-30
status: complete
---

# Quick Task 261230-eky: 修复 ARCHITECTURE.md CLI 面漂移 Summary

**.planning/codebase/ARCHITECTURE.md 两处 CLI 面文本同步至 CLAUDE.md 生成块基准（逐字节一致），codebase 全目录三类漂移标记清零，CLAUDE.md 再生成不再复活旧子命令叙事**

## Performance

- **Duration:** 1 min
- **Started:** 2026-12-30T02:35:25Z
- **Completed:** 2026-12-30T02:36:10Z
- **Tasks:** 2
- **Files modified:** 1

## Accomplishments
- `.planning/codebase/ARCHITECTURE.md` 第 38 行（Component Responsibilities「CLI 入口」行）与第 132 行（Entry Points Responsibilities 行）替换为 `.claude/CLAUDE.md` 第 157/212 行的现文本，实测命令面：root callback（带 PROMPT 一次性执行 / 无 PROMPT 进 REPL）、tools/stats/doctor 与 config/sessions/memory 子命令；MCP 不再被描述为子命令
- `.planning/codebase/` 全目录 7 个 .md 清扫通过：旧职责行清单、旧表格单元格、`tests/property`、`test_shell_threat`、`hypothesis`（-i）五类标记全部零命中
- 范围守卫成立：src/、tests/、`.claude/CLAUDE.md` 零变更；会话前已脏的 `.planning/config.json`、`.planning/state.json`、`.planning/ui-reviews/` 未被提交

## Task Commits

1. **Task 1: 同步 ARCHITECTURE.md 两处 CLI 面文本至 CLAUDE.md 现行基准（逐字）** - `a010cfd` (docs)
2. **Task 2: codebase 目录漂移清扫与范围守卫（只读断言）** - 无独立 commit（只读清扫通过，文件交付物已包含在 Task 1 commit 中，无新变更可提交）

**Plan metadata:** 由 orchestrator Step 8 处理（本 executor 不提交 SUMMARY/STATE/PLAN）

## Files Created/Modified
- `.planning/codebase/ARCHITECTURE.md` - 第 38/132 两行整行替换为 CLAUDE.md 基准文本；行数不变（174 行），其余行一字未动

## Decisions Made
- 两处替换逐字取自 `.claude/CLAUDE.md`（e74c3c5 后的生成块文本），满足「逐字节一致」硬约束，使 `sed -n '38p'` / `grep -F` 断言成立
- 基准文本中的 `cli.py:330`（实测 `run_repl(` 调用在 cli.py:328）按计划第 71 行指令原样继承、不单独改写——修正需两文件同步，属后续任务候选
- Task 2 验证全绿后无新文件变更，不创建空提交；任务边界通过 SUMMARY 记录体现

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
None - 两处 grep 基线在 `.claude/CLAUDE.md` 各唯一命中一行（157/212），替换与校验一次通过。

## Known Deviations (inherited, per plan)
- 基准文本 `cli.py:330` vs 实测 cli.py:328（偏差 2 行）：按计划「已知偏差登记（不修）」继承。若日后修 `.claude/CLAUDE.md` 基准，`.planning/codebase/ARCHITECTURE.md` 第 132 行需同步。

## User Setup Required

None - 纯文档任务，无外部服务配置。

## Next Steps
- CLAUDE.md 架构块再生成（gsd-map-codebase / gsd-docs-update）时不再复活旧叙事
- 范围外登记项保持不动：`.planning/quick/261229-qpe-*/261229-qpe-SUMMARY.md` 为历史任务记录，非活文档
- 候选后续：若修正 `cli.py:330`→`328` 行号引用，需 `.claude/CLAUDE.md` 与 `.planning/codebase/ARCHITECTURE.md` 两文件同步改

## Self-Check: PASSED

- FOUND: `.planning/codebase/ARCHITECTURE.md`（已修改并提交 a010cfd）
- FOUND: `261230-eky-SUMMARY.md`（本文件）
- FOUND: commit `a010cfd` 为 HEAD 祖先
- 逐字校验：ARCHITECTURE.md:38 == CLAUDE.md:157、ARCHITECTURE.md:132 == CLAUDE.md:212（Task 1 automated 门 PASS）
- 漂移清扫：五类标记全目录零命中；src/、tests/、`.claude/CLAUDE.md` 零变更（Task 2 automated 门 PASS）
- 快速任务，无 coverage 块要求；未运行 pytest

---
*Phase: quick-261230-eky*
*Completed: 2026-12-30*
