# Phase 04 — UI Review (Terminal UI Surface)

**Audited:** 2026-12-28
**Baseline:** Abstract 6-pillar standards (no UI-SPEC.md). Project is a Python CLI (jackAgent); the audited user-facing surface is `src/jackagent/cli.py` (typer commands, doctor, memory governance commands) and `src/jackagent/ui/render.py` (rich REPL renderer), Simplified Chinese copy per project convention.
**Screenshots:** not captured (no dev server — CLI project; ports 3000/5173/8080 unreachable; no web frontend exists)
**Interaction captures:** off (workflow.ui_interaction_capture is false)

---

## Pillar Scores

| Pillar | Score | Key Finding |
|--------|-------|-------------|
| 1. Copywriting | 3/4 | Honest, actionable Chinese copy throughout — but the phase's new observability metrics (outcome/candidate/retained/discarded/provenance) appear in **zero** user-facing CLI strings; `session show` still renders `[记忆写入]` with only bank/chars. |
| 2. Visuals | 3/4 | Doctor/status/list layouts are consistent `key：detail` rows; doctor uses text-only `[OK]/[WARN]/[FAIL]` markers with no visual weight differentiation for WARN. |
| 3. Color | 2/4 | REPL (render.py) uses semantic rich styles (cyan/green/red/yellow); doctor and all memory commands use bare `typer.echo` with no styling at all — two divergent visual languages in one product. |
| 4. Typography | N/A | Terminal UI: single monospace text channel, no font sizes/weights controllable; no width or case drift found across all output strings. |
| 5. Spacing | 3/4 | `memory list` puts preview on an indented continuation line while `memory search` inlines it — same data, two different layouts; otherwise uniform `：` separators and blank-line discipline. |
| 6. Experience Design | 3/4 | Excellent state coverage (confirmation gating, non-tty guard, empty states, warn-only degradation, typed exit codes); deduced metrics-invisible gap plus no pagination hint beyond `共 N 条（显示 M 条）`. |

**Overall: 14/18 applicable** (Typography N/A — terminal surface)

---

## Top 3 Priority Fixes

1. **Phase 04 observability metrics are invisible in the human CLI surface.** All six VAL/OBS metric fields (`outcome`, `candidate_count`, `retained_count`, `discarded_count`, `reason`, `provenance_available/provenance_missing`) are written to Session/trace JSONL only — `grep -n "outcome\|candidate_count\|provenance" src/jackagent/cli.py` returns nothing. `session show` renders `[记忆写入] bank=… chars=…` (cli.py ~line 638) and `[记忆检索] … hits=…` with no provenance fields. This directly undercuts the phase's stated goal ("users can diagnose what retention kept and discarded"). Fix: extend the record formatters in cli.py (`_format_*_record` helpers, lines ~600–645) to append `outcome=… retained/discarded=…` and `provenance_missing=…` — values are already on the records.
2. **Unify color semantics between doctor/memory commands and the REPL.** doctor's WARN rows (e.g. `Memory 降级` unreachable, `治理能力` 未确认) print plain text while the REPL colors the equivalent degradation event yellow (`render.py:44-52`). Fix: render the doctor loop (cli.py:1254-1261) through a rich `Console` with green/yellow/red styles keyed off `_Check.ok/warn`, keeping the `[OK]/[WARN]/[FAIL]` text markers for non-tty redirection.
3. **Align `memory list` and `memory search` entry rendering.** Search inlines the preview after metadata (`cli.py:668-672`); list emits it as a separately indented line (`cli.py:718-719`). Pick one layout (recommend the search inline form for scanability, with list keeping the document field on its own metadata line) so both commands read identically.

---

## Detailed Findings

### Pillar 1: Copywriting (3/4)
Strengths: copy is consistently Simplified Chinese, full-width punctuation, honest states, stable reason codes surfaced verbatim (`不可用（{reason}）` cli.py:653; `删除不支持：…` cli.py:708), actionable recovery hints (`请执行 export {env_var}=…` cli.py:936; `执行 jackagent config trust` cli.py:921), explicit "不影响对话" reassurance on degradation rows (cli.py:1049, 1121), good empty state (`未找到相关记忆。` cli.py:664) and cancel copy (`已取消。` cli.py:1386, 1417).
Findings:
- **(Priority fix 1)** The phase's own deliverables are not user-visible copy anywhere: no command prints outcome/candidate/retained/discarded counts or provenance availability. `session show`'s `[记忆写入]`/`[记忆检索]` formatters (cli.py ~608-645) predate plan 04-01's additive fields and were not updated.
- Minor: "Bank 状态：未检查" (memory status, cli.py:1289) vs doctor's "未启用（未检查）" (cli.py:1150-1153) — two vocabularies for the same unchecked concept.

### Pillar 2: Visuals (3/4)
- Doctor rows have a clear uniform grammar: `[STATUS] label：detail` (cli.py:1254-1261); the six memory rows read as one coherent block in declared order (长期记忆 → Bank 身份 → Hindsight 服务 → Bank 状态 → 治理能力 → Memory 降级), legacy row first as contracted.
- `memory status` is a consistent `key：value` block (cli.py:1266-1301).
- Weakness: WARN rows differ from OK rows by text only; a user scanning doctor for problems gets no visual anchor (no style, no indent, no symbol beyond the bracket token).

### Pillar 3: Color (2/4)
- `src/jackagent/ui/render.py` — 6 style usages, all semantic and correct: cyan for tool-call progress (lines 95, 120), green/red for tool success/failure (137), yellow for memory degradation warning (48), bold red for errors (62).
- `src/jackagent/cli.py` — 91 `typer.echo` calls, zero styled output. doctor and all memory governance commands are monochrome even for WARN/FAIL conditions. This is a 60/30/10-style violation in terminal terms: the accent channel (color-as-status) exists in the product but is absent from its most status-dense screen (doctor).

### Pillar 4: Typography — N/A
Terminal surface: no font sizes, weights, or families are controllable or used. Audited the closest analogues (label casing/width consistency): all English tokens (`OK/WARN/FAIL`, `Memory Bank`, `API`, `bank=`, `chars=`) are uniformly rendered; no drift found. No findings; score withheld as N/A per CLI-surface rationale.

### Pillar 5: Spacing (3/4)
- Consistent full-width colon `：` between labels and details across doctor, status, and list headers.
- Inconsistency: `memory search` entries inline `preview` (cli.py:668-672) vs `memory list` entries placing it on a 3-space-indented next line (cli.py:718-719) — same entry shape, two spatial treatments.
- `memory list` pagination header `共 {total} 条记忆（显示 {shown} 条）：` (cli.py:712) is good; no offset/next-page hint beyond `--offset` help text (minor).

### Pillar 6: Experience Design (3/4)
Strong coverage verified in code:
- Destructive confirmation: `typer.confirm(..., default=False)` with explicit detail block, `--yes` opt-out, and a non-tty hard exit (`cli.py:685-691`) — declined path mutates nothing and exits cleanly (`已取消。`).
- Empty/disabled states: every memory subcommand guards 未启用 with a distinct stderr message and typed exit code (cli.py:1313, 1340, 1367, 1406); doctor renders explicit `未启用（未检查）` rows instead of hiding them.
- Degradation: warn-only, exit-preserving (doctor exit rule cli.py:1262-1263 untouched by WARN); zero-hit recall treated as normal per P-04-05.
- Typed exit codes (ExitCode.ERROR/USAGE) on every failure branch audited.
Gaps:
- Priority fix 1 (metrics invisible) is also an experience gap: the user cannot answer "what did retention discard?" without opening the JSONL.
- No `next page` affordance when `shown < total` in `memory list` (user must know `--offset` exists).

---

## Registry Safety
Skipped — `components.json` absent (no shadcn); no third-party UI registries apply to a Python/typer/rich project.

## Files Audited
- `src/jackagent/cli.py` (1426 lines — doctor checks/loop, memory status/search/list/delete/clear, session record formatters, confirmation helper)
- `src/jackagent/ui/render.py` (176 lines — TextRenderer/JsonRenderer, event styling)
- `src/jackagent/ui/repl.py` (context: command dispatch surface)
- Phase plans/summaries 04-01/02/03 (`.planning/phases/04-memory-observability-behavioral-acceptance/`)
