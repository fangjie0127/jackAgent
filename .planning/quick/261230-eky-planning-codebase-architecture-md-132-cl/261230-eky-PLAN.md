---
phase: quick-261230-eky
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - .planning/codebase/ARCHITECTURE.md
autonomous: true
requirements: []
estimate:
  tokens: 20000
  raw_tokens: 20000
  tasks: 2
  confidence: low
must_haves:
  truths:
    - .planning/codebase/ARCHITECTURE.md 的 Component Responsibilities「CLI 入口」行与 Entry Points 职责行描述实测命令面：root callback（带 PROMPT 一次性执行 / 无 PROMPT 进 REPL）+ tools/stats/doctor 与 config/sessions/memory 三组子命令；MCP 仅是 doctor 检查项，不被描述为子命令。
    - 修复后的两行与 .claude/CLAUDE.md 架构生成块（source:ARCHITECTURE.md 标记，e74c3c5 后基准）对应两行逐字节一致；日后从 codebase 文档重建 CLAUDE.md 不再复活旧叙事。
    - .planning/codebase/ 全目录 7 个 .md 对三类漂移标记零残留：旧 CLI 子命令叙事、幽灵测试路径（tests/property 与 test_shell_threat）、属性测试框架名（hypothesis）；src/、tests/ 与 .claude/CLAUDE.md 本体零改动。
  artifacts:
    - .planning/codebase/ARCHITECTURE.md
  key_links:
    - from: .planning/codebase/ARCHITECTURE.md
      to: .claude/CLAUDE.md
      via: CLAUDE.md 架构块由本文件经 GSD 标记再生成；两处修复行与 CLAUDE.md 现行文本逐字一致
    - from: .planning/codebase/ARCHITECTURE.md
      to: src/jackagent/cli.py
      via: Entry Points 行号引用与 @app.callback/@app.command/add_typer 实测注册一致
---

<objective>
修复 `.planning/codebase/ARCHITECTURE.md` 的 CLI 面漂移（上游源文件）：上一任务 e74c3c5 已把 `.claude/CLAUDE.md` 修到实测命令面，但 CLAUDE.md 的架构块由 `.planning/codebase/ARCHITECTURE.md` 经 GSD 标记（source:ARCHITECTURE.md）再生成——上游不修，漂移会在下次再生成时回归。本任务把上游两行同步到 e74c3c5 后的 CLAUDE.md 现行文本（逐字），并对 `.planning/codebase/` 全目录做一次漂移清扫。

Purpose: CLAUDE.md 的架构块是 agent 理解本项目 CLI 面的第一来源，其上游源文件失真会让修复无法持久。
Output: `.planning/codebase/ARCHITECTURE.md` 两行与生成基准逐字一致；全目录三类漂移标记零残留。纯文档修复，不触碰 src/、tests/、.claude/CLAUDE.md。

规划期实测基线（executor 可直接采用，行号已复核）：
- 真实命令面：root callback `@app.callback(invoke_without_command=True)`（cli.py:208）；带 PROMPT 经 `_run_one_shot` 一次性执行（调用点 cli.py:325），无 PROMPT 进 REPL（`run_repl(` 调用点实测 cli.py:328；CLAUDE.md 基准文本写 330，为逐字一致按基准继承，见 Task 1 第 3 条）；`tools`（装饰器 :521）/`stats`（:783）/`doctor`（:1222）；子应用注册 cli.py:194-199——`config`：init(:823)/path(:840)/show(:851)/trust(:863)/untrust(:878)，`sessions`：list(:558)/show(:569)/delete(:772)，`memory`：status(:1266)/search(:1304)/list(:1331)/delete(:1358)/clear(:1398)。MCP 无子命令，仅是 doctor 的检查项（`_check_mcp`，cli.py:1183）。
- 漂移清单（MUTABLE-SCOPE，规划期 rg 全目录实测写死）：`.planning/codebase/` 下仅 `ARCHITECTURE.md` 需修，共两行——:38（Component Responsibilities 表「CLI 入口」行的旧职责单元格）与 :132（Entry Points `**CLI 主入口：**` 下的旧职责行）。其余 6 个文档（CONCERNS/CONVENTIONS/INTEGRATIONS/STACK/STRUCTURE/TESTING）对三类漂移标记全部零命中。
- 保留不动（规划期已核实与真实命令面相符）：STRUCTURE.md:14「Typer CLI 入口与子命令」、STRUCTURE.md:105「新 CLI 子命令」指引、CONCERNS.md:16「CLI subcommands into separate modules」——tools/stats/doctor + 三组子应用确为子命令，措辞为真。
- 范围外登记（本计划不修，后续任务候选）：`.planning/quick/261229-qpe-1-claude-claude-md-entry-points-run-repl/261229-qpe-SUMMARY.md` 含旧叙事原文——那是历史任务记录（记录当时发现并修复的内容），不是活文档，不修；`.planning/`、`docs/`、`.claude/` 其余文件对旧叙事零命中。
- 措辞基准参照：提交 e74c3c5（CLAUDE.md CLI 面修正）与 79763a6（SKILL.md 修正）；本任务的唯一措辞来源是 e74c3c5 后 `.claude/CLAUDE.md` 的现行文本。

Out of scope: 一切 src/ 与 tests/ 代码、`.claude/CLAUDE.md` 本体（它是本任务的基准，只读）、`.planning/codebase/` 其余 6 个文档、上述范围外登记项。
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@.claude/CLAUDE.md
@.planning/codebase/ARCHITECTURE.md
@.planning/STATE.md
</context>

<tasks>

<task type="auto">
  <name>Task 1: 同步 ARCHITECTURE.md 两处 CLI 面文本至 CLAUDE.md 现行基准（逐字）</name>
  <files>.planning/codebase/ARCHITECTURE.md</files>
  <action>
先读基准：`.claude/CLAUDE.md` 第 155-157 行（Component Responsibilities 表「CLI 入口」行）与第 210-213 行（Entry Points 一节的 Responsibilities 行）。这两行是 e74c3c5 修正后的生成块文本，是本任务的唯一措辞来源，不得自行改写、增删行号引用或调整标点。

对 `.planning/codebase/ARCHITECTURE.md` 做两处整行替换（其余行一字不动，行数保持不变，保证后续按行号校验稳定）：

1. 第 38 行（Component Responsibilities 表「CLI 入口」行）：整行替换为 CLAUDE.md 第 157 行的现文本——职责单元格为「root callback（带 PROMPT 一次性执行 / 无 PROMPT 进 REPL）、tools/stats/doctor 与 config/sessions/memory 子命令、错误映射到退出码」，File 列与整行结构随基准文本一并取用。
2. 第 132 行（Entry Points 一节 `**CLI 主入口：**` 标题下的 `- Responsibilities:` 行）：整行替换为 CLAUDE.md 第 212 行的现文本（root callback 段落，含 `@app.callback(invoke_without_command=True)`、cli.py:208/325/330、tools/stats/doctor 行号、三组子应用括注、MCP 检查项说明与 ExitCode 结尾）。
3. 已知偏差登记（不修）：基准文本中的「cli.py:330」指 REPL 入口，实测 `run_repl(` 调用在 cli.py:328，偏差 2 行；为满足「与生成基准逐字节一致」的硬约束，按基准原样继承，不在本任务单独改写（若日后修基准，两文件需同步）。
4. 保持原样：第 38 行上下的表头与其余组件行、第 129 行 `**CLI 主入口：**` 标题、Entry Points 的 `**python -m：**` 小节、以及文件内其余全部章节。
  </action>
  <verify>
    <automated>test "$(sed -n '38p' .planning/codebase/ARCHITECTURE.md)" = "$(grep -F 'root callback（带 PROMPT 一次性执行' .claude/CLAUDE.md)" && test "$(sed -n '132p' .planning/codebase/ARCHITECTURE.md)" = "$(grep -F 'subcommand_metavar' .claude/CLAUDE.md)"</automated>
  </verify>
  <done>ARCHITECTURE.md 第 38 行与 CLAUDE.md 第 157 行逐字节相等、第 132 行与第 212 行逐字节相等（HEAD 两处均为旧文本，期望相等）；git 变更仅 `.planning/codebase/ARCHITECTURE.md` 两行整行替换，行数不变。</done>
</task>

<task type="auto">
  <name>Task 2: codebase 目录漂移清扫与范围守卫（只读断言）</name>
  <files>.planning/codebase/ARCHITECTURE.md</files>
  <action>
只读清扫 `.planning/codebase/` 全部 7 个 .md（ARCHITECTURE / CONCERNS / CONVENTIONS / INTEGRATIONS / STACK / STRUCTURE / TESTING），断言三类漂移标记零残留：
1. 旧 CLI 面叙事：虚构的 Entry Points 职责行清单，以及把 MCP 列入子命令的旧表格单元格（Task 1 已修两处，全目录不应再有第二处）。
2. 幽灵测试路径：指向不存在的 property 测试目录/测试文件的任何引用。
3. 属性测试框架叙事：任何把未安装框架描述为本项目测试机制的文字。

规划期已实测：除 Task 1 两处外全目录零命中；STRUCTURE.md:14、STRUCTURE.md:105、CONCERNS.md:16 三处「子命令」措辞经核实为真（tools/stats/doctor + config/sessions/memory 三组子应用确为子命令），保留不动。若清扫发现本应零命中的标记出现残留，只修 ARCHITECTURE.md 对应行并回到 Task 1 的基准文本，不引入新措辞；其余 6 个文件预期零改动。

范围守卫：两个任务均不得触碰 src/、tests/、`.claude/CLAUDE.md`；执行后本任务新增的 git 变更仅限 `.planning/codebase/ARCHITECTURE.md`（`.planning/config.json`、`.planning/state.json`、`.planning/ui-reviews/` 为会话开始前已有的脏文件，不属于本任务，不得提交）。纯文档任务，不运行 pytest。
  </action>
  <verify>
    <automated>DOCS=$(cat .planning/codebase/*.md) && test "$(grep -cF 'run/repl、config、session、mcp、trace' <<<"$DOCS")" = "0" && test "$(grep -cF '配置/信任/会话/MCP 子命令' <<<"$DOCS")" = "0" && test "$(grep -cF 'tests/property' <<<"$DOCS")" = "0" && test "$(grep -cF 'test_shell_threat' <<<"$DOCS")" = "0" && test "$(grep -ci 'hypothesis' <<<"$DOCS")" = "0" && CHANGED=$(git diff --name-only HEAD) && test "$(printf '%s\n' "$CHANGED" | grep -cE '^(src|tests)/|^\.claude/CLAUDE\.md')" = "0"</automated>
  </verify>
  <done>五类标记全目录零残留：旧职责行清单 HEAD=1 期望 0、旧表格单元格 HEAD=1 期望 0、幽灵目录 HEAD=0 期望 0、幽灵测试文件名 HEAD=0 期望 0、框架名 -i HEAD=0 期望 0；src/、tests/、.claude/CLAUDE.md 零变更；STRUCTURE.md 与 CONCERNS.md 三处「子命令」措辞保持原样。</done>
</task>

</tasks>

<verification>
- Task 1 与 Task 2 的 automated 门全绿。
- `git diff --name-only HEAD` 中本任务新增变更仅 `.planning/codebase/ARCHITECTURE.md`；不提交会话前已存在的脏文件。
- 未运行 pytest（纯文档任务，验证全部为只读 grep/sed/git 检查）。
</verification>

<success_criteria>
- `.planning/codebase/ARCHITECTURE.md` 两处 CLI 面文本与 `.claude/CLAUDE.md` 基准逐字节一致，旧叙事在 `.planning/codebase/` 全目录零残留。
- 日后从 codebase 文档再生成 CLAUDE.md 架构块时，不再复活失真的子命令清单（含把 MCP 描述为子命令的旧单元格）。
- src/、tests/、`.claude/CLAUDE.md` 未被触碰；范围外登记项未被改动。
</success_criteria>

<output>
Create `.planning/quick/261230-eky-planning-codebase-architecture-md-132-cl/261230-eky-SUMMARY.md` when done
</output>
