---
phase: quick-261229-qpe
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - .claude/CLAUDE.md
  - .claude/skills/verify-shell-gate/SKILL.md
autonomous: true
requirements: []
estimate:
  tokens: 24000
  raw_tokens: 24000
  tasks: 2
  confidence: low
must_haves:
  truths:
    - .claude/CLAUDE.md 的 Entry Points 与 Component Responsibilities 描述与 src/jackagent/cli.py 的实际命令面一致：root callback（带 PROMPT 一次性执行、无 PROMPT 进 REPL）+ tools/stats/doctor 与 config/sessions/memory 三组子命令；MCP 仅作为 doctor 检查项出现，不被描述为子命令。
    - .claude/skills/verify-shell-gate/SKILL.md 的运行入口指向真实存在的 tests/unit/test_shell_security.py，且「工具与理由」「失败怎么读」描述的是该文件实际的确定性参数化用例形态，而非仓库中不存在的属性测试框架。
    - 两个文件中不再有任何指向不存在路径的引用；CLAUDE.md Project Skills 表中 verify-shell-gate 行的描述与 SKILL.md frontmatter description 逐字一致。
  artifacts:
    - .claude/CLAUDE.md
    - .claude/skills/verify-shell-gate/SKILL.md
  key_links:
    - from: .claude/CLAUDE.md
      to: .claude/skills/verify-shell-gate/SKILL.md
      via: Project Skills 表引用的 description 逐字同步
    - from: .claude/skills/verify-shell-gate/SKILL.md
      to: tests/unit/test_shell_security.py
      via: 「怎么跑」与「同步规则」命令引用真实测试文件
    - from: .claude/CLAUDE.md
      to: src/jackagent/cli.py
      via: Entry Points 描述与 @app.command/@app.callback 实测命令面一致
---

<objective>
修复两处文档漂移：(1) `.claude/CLAUDE.md` 的 CLI 面描述（Entry Points、Component Responsibilities 的 CLI 行、Project Skills 表引用的 skill 描述）；(2) `.claude/skills/verify-shell-gate/SKILL.md` 对不存在测试文件的路径引用与失实的测试机制叙述。

Purpose: CLAUDE.md 与 skill 文件是 agent 与开发者理解本项目 CLI 面和验证入口的第一来源，失真描述会直接误导后续执行与验证。
Output: 两个文档文件与实测代码面一致；不触碰 src/ 代码。

规划期实测基线（executor 复核过的事实，直接采用）：
- `src/jackagent/cli.py` 全部命令注册：root callback `@app.callback(invoke_without_command=True)`（cli.py:208，`subcommand_metavar="[PROMPT] COMMAND [ARGS]..."`，选项 `--model --provider --resume --continue --output-format --approval --mode --no-memory --no-trace --trust-project-config --version/-V`；带 PROMPT 经 `_run_one_shot` 一次性执行后退出 cli.py:325，无 PROMPT 进 REPL `run_repl` cli.py:330）；`tools`（:521）、`stats`（:783）、`doctor`（:1222）；子应用 `config`：init(:823)/path(:840)/show(:851)/trust(:863)/untrust(:878)；`sessions`：list(:558)/show(:569)/delete(:772)；`memory`：status(:1266)/search(:1304)/list(:1331)/delete(:1358)/clear(:1398)。无其他子命令。MCP 仅为 doctor 的 `_check_mcp` 检查项（cli.py:1183）。
- `tests/property/` 目录不存在（`git log --all -- tests/property/` 无记录）；shell 威胁测试在 `tests/unit/test_shell_security.py`（1677 行，纯 pytest，24 处 `parametrize`，无属性测试框架用例）。
- 属性测试框架不是本项目依赖：`pyproject.toml`、`uv.lock` 均无，`tests/` 零引用。SKILL.md 中描述该框架的「工具与理由」「失败怎么读」段落全部失实。
- SKILL.md 覆盖表中的代码标识符全部真实存在，保留不动：`_DESTRUCTIVE_TEXT`（shell.py:96）、`CWD_CHANGING_COMMANDS`（:88）、`_change_dir`（:748）、`_unknown_dir`（:789）、`_flag_text`（:822）、`_MAX_SUBSTITUTION_DEPTH`（:417）、`_analyse`（:438）、`_analyse_inner`（:826）、`WorkspaceBoundary.contains`（paths.py:109）、`_needs_path_approval`（policy.py:307）；`shell_threat` 由 `src/jackagent/security/shell.py` 导出（测试文件头部 import 可证）。
- SKILL.md 引用的其他路径均真实：`src/jackagent/security/shell.py`（1232 行，与文中「1232 行解析器」一致）、`paths.py`、`policy.py`、`docs/adr/0005-project-config-trust-and-remember-granularity.md`；`.venv/bin/python` 存在。

范围外备注（本任务不改，已锁定两文件编辑范围）：`.planning/codebase/ARCHITECTURE.md:132` 携带同一处 CLI 面失真（CLAUDE.md 的 architecture 块由它经 GSD marker 生成），若日后从 codebase 文档重建 CLAUDE.md 会复活失真，需另行开 quick 任务修上游源文件。

Out of scope: 一切 src/ 代码、`.planning/` 其他文件、`AGENTS.md`（已核，无失真）。
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@.claude/CLAUDE.md
@.claude/skills/verify-shell-gate/SKILL.md
@src/jackagent/cli.py
@tests/unit/test_shell_security.py
@.planning/STATE.md
</context>

<tasks>

<task type="auto">
  <name>Task 1: 修 verify-shell-gate SKILL.md — 路径替换 + 测试机制叙述与真实套件对齐</name>
  <files>.claude/skills/verify-shell-gate/SKILL.md</files>
  <action>
先读 `tests/unit/test_shell_security.py` 头部约 30 行与其中 2-3 个代表性用例，确认其形态（纯 pytest + `parametrize`、直接 import `shell_threat` 等），再动笔。

逐节修改 `.claude/skills/verify-shell-gate/SKILL.md`：

1. frontmatter `description`（第 3 行）：仅把其中指向不存在测试文件 `test_shell_threat.py` 的路径引用替换为 `tests/unit/test_shell_security.py`，其余文字逐字保留（Task 2 要把它同步进 CLAUDE.md，保持最小 diff）。
2. 「怎么跑」：命令改为 `.venv/bin/python -m pytest tests/unit/test_shell_security.py -q`。改完后真实跑一次这条命令（这是单文件定向运行，不是全量）：绿色才继续，并把实测耗时写进该节替换掉旧的时间声明；若红色，停止执行本任务并在 SUMMARY 报告失败用例，不得把红色套件写进文档。「绿色 = …守住承诺」一句改为按真实用例空间表述（「绿色 = 当前代码在既有参数化用例覆盖的输入空间内守住承诺」）。
3. 「工具与理由」：整段改写。删除对未安装属性测试框架的全部叙述（该框架不在 `pyproject.toml`、`uv.lock`，`tests/` 零引用），改为事实陈述：`tests/unit/test_shell_security.py` 用确定性参数化回归用例（24 处 `parametrize`）直接驱动真实的 `src/jackagent/security/shell.py`（1232 行解析器），每个用例在编写时已知操作真值，无需第二实现做 oracle。
4. 「失败怎么读」：改写机制描述——普通 pytest 失败输出会给出失败用例名与参数化 case，不需要属性测试框架的最小化/种子复现叙述。保留两条判定语义不变：漏判类失败先人工确认命令语义，确认是真漏判则修 `shell.py`、不许弱化断言；误报类失败先查测试文件头部已记录的接受误报（读 `tests/unit/test_shell_security.py` 头部注释核实「引号内操作符按真重定向处理」的接受记录是否仍在，若措辞有出入按实际注释措辞改写引用），新误报按真 bug 对待。
5. 「改动后必须做变异验证」：保留小节与 scratch 变异流程（临时改坏任一守卫 → 套件红 → 还原 → 绿），只删除其中框架专属措辞。
6. 覆盖表、性质声明、「明确不覆盖」（ADR 0005）、「同步规则」的逻辑：全部保留——覆盖表标识符已逐一核对真实存在（见 objective 实测基线），无需改动；「同步规则」仅把其中的 git log 路径同样替换为 `tests/unit/test_shell_security.py`。
7. 不改文件结构与小节顺序；不新增小节。
  </action>
  <verify>
    <automated>! grep -n 'tests/property' .claude/skills/verify-shell-gate/SKILL.md && ! grep -in 'hypothesis' .claude/skills/verify-shell-gate/SKILL.md && [ "$(grep -c 'tests/unit/test_shell_security.py' .claude/skills/verify-shell-gate/SKILL.md)" -ge 3 ] && test -f tests/unit/test_shell_security.py && test -f docs/adr/0005-project-config-trust-and-remember-granularity.md && test -f .venv/bin/python</automated>
  </verify>
  <done>SKILL.md 三处旧路径引用（HEAD=3，期望 0）与两行属性测试框架叙述（`grep -in` HEAD=2，期望 0）全部消失；`tests/unit/test_shell_security.py` 出现不少于 3 处（HEAD=0）；「怎么跑」中的命令经真实运行验证为绿；覆盖表与 ADR 引用保持不变。</done>
</task>

<task type="auto">
  <name>Task 2: 修 CLAUDE.md — Entry Points 与 CLI 组件行对齐实测命令面，同步 skill 描述</name>
  <files>.claude/CLAUDE.md</files>
  <action>
逐处修改 `.claude/CLAUDE.md`（只动 CLI 面相关行，其余内容一字不改；`<!-- GSD:... -->` 标记行保持原样，只改标记块内的正文）：

1. Entry Points 一节（architecture 块内「## Entry Points」）的 Responsibilities 行：把虚构的子命令清单改为实测命令面——root callback（`src/jackagent/cli.py:208`，`invoke_without_command=True`）：带 PROMPT 参数经 `_run_one_shot` 一次性执行后退出（cli.py:325），无 PROMPT 进入 REPL（`run_repl`，cli.py:330，UI 在 `src/jackagent/ui/repl.py`）；选项 `--model --provider --resume --continue --output-format --approval --mode --no-memory --no-trace --trust-project-config --version/-V`；子命令 `tools`/`stats`/`doctor` 与三组子应用 `config`（init/path/show/trust/untrust）、`sessions`（list/show/delete）、`memory`（status/search/list/delete/clear）；「错误→退出码（`ExitCode`）」保留。写明 MCP 没有 子命令，仅是 doctor 的检查项（`_check_mcp`，cli.py:1183）。可给关键行附行号引用（与 objective 实测基线一致）。
2. Component Responsibilities 表「CLI 入口」行：职责列改为真实面（root callback 一次性执行/进 REPL + tools/stats/doctor/config/sessions/memory 子命令、错误映射到退出码），不再把 MCP 列入 子命令；File 列不变。
3. Project Skills 表 verify-shell-gate 行：把描述引号内容替换为 Task 1 改好的 SKILL.md frontmatter `description` 全文，逐字一致（引号内的路径随 Task 1 更新）。
4. 全文快速复查其余 CLI 面相关行：Entry Points 的 Location 两条（`src/jackagent/cli.py`、`src/jackagent/__main__.py`，均真实存在）、Triggers 行、REPL 组件行（`src/jackagent/ui/repl.py` 真实）不动；与 CLI 面无关的内容（约束、栈、约定、记忆治理等）一律不改。
  </action>
  <verify>
    <automated>! grep -n 'run/repl' .claude/CLAUDE.md && ! grep -n 'tests/property' .claude/CLAUDE.md && ! grep -n 'MCP 子命令' .claude/CLAUDE.md && [ "$(grep -cF '[PROMPT]' .claude/CLAUDE.md)" -ge 1 ] && [ "$(grep -cE 'tools/stats/doctor' .claude/CLAUDE.md)" -ge 1 ] && [ "$(grep -c 'tests/unit/test_shell_security.py' .claude/CLAUDE.md)" -ge 2 ] && python3 -c "import pathlib, re; skill = pathlib.Path('.claude/skills/verify-shell-gate/SKILL.md').read_text(encoding='utf-8'); claude = pathlib.Path('.claude/CLAUDE.md').read_text(encoding='utf-8'); desc = re.search(r'^description: \"(.*)\"$', skill, re.M).group(1); assert desc in claude, 'skills row out of sync with SKILL.md description'"</automated>
  </verify>
  <done>CLAUDE.md 中虚构子命令清单（`run/repl` HEAD=1，期望 0）与旧测试路径引用（HEAD=1，期望 0）消失，对 MCP 子命令的宣称（HEAD=1，期望 0）消失；Entry Points 含 root callback 的 `[PROMPT]` 形态（期望不少于 1 处，HEAD=0）与 tools/stats/doctor 命令面（HEAD=0）；Project Skills 表描述与 SKILL.md frontmatter description 逐字一致（python 断言通过）；其余章节零改动（git diff 仅上述三处）。</done>
</task>

</tasks>

<verification>
- 全仓只读扫描确认无残留引用：`grep -rn 'tests/property' .claude/ AGENTS.md` 无命中；`grep -rn 'run/repl' .claude/CLAUDE.md` 无命中。
- 两个文件仅被本计划修改：`git diff --stat` 只含 `.claude/CLAUDE.md` 与 `.claude/skills/verify-shell-gate/SKILL.md`。
- 未触碰任何 src/ 或 tests/ 文件：`git diff --name-only | grep -E '^(src|tests)/'` 无输出。
</verification>

<success_criteria>
- CLAUDE.md 的 Entry Points、Component Responsibilities CLI 行与 `cli.py` 实测命令面一致，skills 表描述与 SKILL.md 同步。
- SKILL.md 的运行入口、失败读法、工具叙述与 `tests/unit/test_shell_security.py` 的真实形态一致，且该套件实测为绿。
- 两个文件中不再存在指向不存在路径或不存在依赖的描述。
</success_criteria>

<output>
Create `.planning/quick/261229-qpe-1-claude-claude-md-entry-points-run-repl/261229-qpe-SUMMARY.md` when done
</output>
