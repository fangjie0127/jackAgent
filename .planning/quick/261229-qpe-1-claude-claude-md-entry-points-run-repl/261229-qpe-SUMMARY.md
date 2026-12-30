---
phase: quick-261229-qpe
plan: 01
subsystem: docs
tags: [docs, cli, skill, verify-shell-gate, drift-fix, entry-points]
requires: []
provides:
  - CLAUDE.md Entry Points / Component Responsibilities 与 cli.py 实测命令面一致（root callback + tools/stats/doctor + config/sessions/memory，MCP 无子命令）
  - verify-shell-gate SKILL.md 指向真实存在的 tests/unit/test_shell_security.py 且测试机制叙述与套件实际形态一致
affects: []
tech-stack:
  added: []
  patterns: []
key-files:
  created: []
  modified:
    - .claude/CLAUDE.md
    - .claude/skills/verify-shell-gate/SKILL.md
decisions:
  - 「误报类失败」的已接受误报记录改引 ADR 0005 原文措辞（引号里的操作符按真重定向处理、grep ">" 按宁可多问处理）——该记录不在测试文件头部注释，计划已预案「措辞有出入按实际注释措辞改写」。
  - 「明确不覆盖」小节按计划指令整节保留（含「生成语法」措辞），未做超出计划范围的改写。
  - 「怎么跑」时长按真实运行结果写为约 0.7 秒（487 passed in 0.73s），替换旧的 0.3 秒声明。
metrics:
  duration: 5m
  completed: 2026-12-30
status: complete
actuals:
  tokens: 11000
  basis: touched
  tasks: 2
  commits: 2
plan_head_before: 46cda4ab314f213b83cdbb8441829c6eee2ad80e
plan_head_after: e74c3c51933fd18653fc5070fb19d92f756e5768
---

# Quick 261229-qpe: CLAUDE.md CLI 面与 SKILL.md 测试入口漂移修复 Summary

修复两处文档漂移：CLAUDE.md 的 CLI 描述（root callback 一次性执行/进 REPL + tools/stats/doctor + 三组子应用，MCP 仅是 doctor 检查项）对齐 cli.py 实测命令面；verify-shell-gate SKILL.md 的路径引用与测试机制叙述对齐真实存在的 tests/unit/test_shell_security.py（487 个确定性参数化用例，实测绿）。

## Task / Commit Table

| Task | Name | Commit | Files |
| ---- | ---- | ------ | ----- |
| 1 | 修 verify-shell-gate SKILL.md — 路径替换 + 测试机制叙述与真实套件对齐 | 79763a6 | .claude/skills/verify-shell-gate/SKILL.md |
| 2 | 修 CLAUDE.md — Entry Points 与 CLI 组件行对齐实测命令面，同步 skill 描述 | e74c3c5 | .claude/CLAUDE.md |

## Accomplishments

- SKILL.md：3 处 `tests/property/test_shell_threat.py` 引用（frontmatter description、怎么跑命令、同步规则 git log）全部替换为 `tests/unit/test_shell_security.py`；「工具与理由」「失败怎么读」改写为与真实套件一致的事实陈述（纯 pytest + 24 处 parametrize + 直接 import `shell_threat`），删除全部 Hypothesis 属性测试框架叙述；「怎么跑」命令真实运行验证为绿（487 passed in 0.73s）；覆盖表、性质声明、ADR 0005 边界、变异验证小节保留。
- CLAUDE.md：Entry Points Responsibilities 改为实测命令面（root callback `invoke_without_command=True` cli.py:208，带 PROMPT 走 `_run_one_shot` cli.py:325，无 PROMPT 进 REPL cli.py:330；tools/stats/doctor 与 config/sessions/memory 三组子应用；MCP 没有子命令，仅是 doctor 的 `_check_mcp` cli.py:1183）；Component Responsibilities「CLI 入口」行同步；Project Skills 表 verify-shell-gate 描述与 SKILL.md frontmatter description 逐字一致（python 断言通过）。
- 全仓残留扫描干净：`.claude/` 与 AGENTS.md 无 `tests/property`、CLAUDE.md 无 `run/repl`、无「MCP 子命令」宣称；src/ 与 tests/ 零改动。

## Deviations from Plan

None — plan executed exactly as written. One plan-baseline correction applied within the plan's own escape hatch:

- **[Baseline correction] 已接受误报记录的实际位置是 ADR 0005，不是测试文件头部**
  - **Found during:** Task 1（按计划步骤 4 先核实）
  - **Issue:** 计划与 SKILL.md 旧文均称「文件头已记录的接受误报（引号里的操作符按真重定向处理）」，实测 `tests/unit/test_shell_security.py` 头部（1-22 行）为 import 与用例常量，无该记录；记录实际在 `docs/adr/0005-project-config-trust-and-remember-granularity.md`（「引号里的操作符仍按真的重定向处理，`grep ">" /etc/hosts` 会要求审批，按『宁可多问』处理」）。
  - **Fix:** 按计划预案「若措辞有出入按实际注释措辞改写引用」，「失败怎么读」改为引用 ADR 0005 及其原文措辞。
  - **Files modified:** .claude/skills/verify-shell-gate/SKILL.md
  - **Commit:** 79763a6

备注：工作区中 `.planning/config.json`、`.planning/state.json` 的未暂存改动与未跟踪的 `.planning/ui-reviews/` 在本任务开始前已存在，非本任务产物，未触碰、未提交。范围外失真源 `.planning/codebase/ARCHITECTURE.md:132`（CLAUDE.md architecture 块的上游源）按计划保持不动，如需修复应另开 quick 任务。

## Verification

- Task 1 automated verify：无 `tests/property`、无 hypothesis（`grep -in` 零命中）、`tests/unit/test_shell_security.py` 出现 4 次（≥3）、测试文件/ADR/`.venv/bin/python` 存在 — PASS
- Task 1 真实套件运行：`.venv/bin/python -m pytest tests/unit/test_shell_security.py -q` → 487 passed in 0.73s — 绿
- Task 2 automated verify：无 `run/repl`、无 `tests/property`、无 `MCP 子命令`、`[PROMPT]` ≥1、`tools/stats/doctor` ≥1、`tests/unit/test_shell_security.py` =2（Naming Patterns 行 + skills 表）— PASS；skills 表描述与 SKILL.md description 逐字一致 python 断言 — PASS
- 全仓只读扫描：`grep -rn 'tests/property' .claude/ AGENTS.md` 零命中；`git diff --name-only | grep -E '^(src|tests)/'` 零输出

## Self-Check: PASSED

- .claude/CLAUDE.md 存在，已提交 e74c3c5（ancestor of HEAD）
- .claude/skills/verify-shell-gate/SKILL.md 存在，已提交 79763a6（ancestor of HEAD）
- 两个任务提交均可从 HEAD 可达；quick 任务无 coverage block 要求
