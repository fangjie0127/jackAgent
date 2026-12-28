# Phase 4: Memory Observability & Behavioral Acceptance - Research

**Researched:** 2026-12-28  
**Domain:** Brownfield Hindsight memory observability, additive audit schemas, CLI doctor behavior, and deterministic CLI-bound acceptance testing  
**Confidence:** HIGH

## User Constraints (from ROADMAP.md / REQUIREMENTS.md — no CONTEXT.md exists)

### Locked Phase Intent

> **Goal**: Users can diagnose effective memory behavior, and the milestone passes deterministic CLI-bound acceptance for retention quality, identity, governance, safety, and pollution defense.  
> **Mode**: mvp  
> **Depends on**: Phase 1, Phase 2, Phase 3  
> **Requirements**: OBS-01, OBS-02, OBS-03, OBS-04, VAL-01, VAL-02, VAL-03, VAL-04, VAL-05, VAL-06  

Success criteria are copied verbatim from `.planning/ROADMAP.md:70-77`:

1. "Doctor reports Hindsight reachability, effective Bank identity/state, governance capability support, and failed-service degradation as separately understandable outcomes."
2. "Retain audit exposes candidate, retained, discarded, and final-write-size counts, while recall audit exposes Bank, hit count, injected size, and provenance availability."
3. "Existing `--no-memory`, Memory status, Memory search, and doctor CLI behavior remains backward compatible."
4. "Deterministic CLI-bound acceptance tests run without a live Hindsight service and prove that secrets and temporary content do not enter default Memory while durable content does."
5. "Acceptance tests prove explicit-config, Project-Identity, Workspace-fallback, and untrusted-config identity behavior; governance list/delete/clear/confirmation/unsupported behavior; and that malicious recall cannot bypass Approval Policy or high-risk tool controls."

### Requirements

| ID | Requirement (verbatim from `.planning/REQUIREMENTS.md:44-56`) |
|----|---------------------------------------------------------------|
| OBS-01 | "doctor 能区分 Hindsight 可达性、Memory Bank 状态、治理能力支持和最终生效的 Bank 身份。" |
| OBS-02 | "retain 审计能显示候选数量、保留数量、丢弃数量和最终写入大小。" |
| OBS-03 | "recall 审计能显示 Bank、命中数量、注入大小和 provenance 可用性。" |
| OBS-04 | "`--no-memory`、Memory status、Memory search 和 doctor 行为保持向后兼容。" |
| VAL-01 | "记忆行为通过 CLI 应用边界验证，不依赖 live Hindsight 服务。" |
| VAL-02 | "测试验证 secrets 不会通过自动或模型触发 retain 到达后端。" |
| VAL-03 | "测试验证临时内容不会进入默认 Memory，而 durable 内容会进入。" |
| VAL-04 | "测试验证 Bank identity 在显式配置、Project Identity、Workspace fallback 和不可信配置下的行为。" |
| VAL-05 | "测试验证治理命令的列表、删除、清空、确认和 unsupported 行为。" |
| VAL-06 | "测试验证恶意记忆不能绕过工具风险控制或 Approval Policy。" |

### Agent Discretion

No CONTEXT.md exists. The concrete data/field names, doctor labels, and acceptance-file layout below are recommendations, not locked user decisions; only the phase intent and requirements above are constraints.

## Project Constraints (from AGENTS.md / .claude/CLAUDE.md)

- Follow high cohesion/low coupling; prefer linear control flow over deep nesting.
- Expose internal state/parameters explicitly; provide defaults only on user-facing external interfaces.
- Keep code self-explanatory; avoid documentation/explanatory comments except a small number of “Why” comments; prefer lint over convention.
- Issue files belong in `.scratch/<feature>/`; `/to-tickets` writes to `.tickets/`.
- GSD workflow enforcement says repo edits should go through a GSD workflow. This RESEARCH.md is the expected GSD planning artifact.
- Existing project skills `verify-jackagent` and `verify-shell-gate` are relevant to user-visible CLI behavior and approval/shell-gate checks.

## Summary

Phase 4 should be an additive observability and acceptance phase, not another memory rewrite. The brownfield implementation already has deterministic Bank identity, sanitized retention, untrusted recall, degradation warnings, governance operations, Session JSONL audits, and trace spans. What is missing is richer retention metrics, recall provenance availability, a decomposed doctor report, and consolidated acceptance at the CLI seam. Extending existing records and spans is lower-risk than introducing a new audit store or provider.

The critical compatibility seam is Session JSONL. Existing records are strict, hand-parsed dataclasses; for example, `MemoryRecallRecord` currently has fields `bank: str`, `query: str`, `hits: int`, and `injected_chars: int`, while `MemoryRetainRecord` has `bank: str`, `chars: int`, `operation_id: str | None`, and `ts: str` [VERIFIED: src/jackagent/core/session.py:162-176]. New metric fields must therefore be optional-with-defaults when parsed from old records and omitted only when semantically absent. Doctor should preserve its existing `[OK] 长期记忆：...` summary line and add separate checks after it; replacing the line would needlessly break human and test compatibility [VERIFIED: src/jackagent/cli.py:1032-1067, 1146-1155].

The testing strategy already exists and is proven. `typer.testing.CliRunner` drives `jackagent.cli.app`; tests monkeypatch `cli_module.MemoryService` to inject `FakeHindsightClient`, monkeypatch `build_chat_model` with `ScriptedChatModel`, and isolate `HOME`/workspace through `conftest.py` [VERIFIED: tests/unit/test_memory_governance.py:19-38; tests/unit/test_cli_approval.py:20-84; tests/conftest.py:9-34]. The milestone-wide suite is currently green outside the sandbox: `uv run pytest -q` produced **1504 passed in 51.92s** [VERIFIED: local test run, 2026-12-28]. Phase 4 can extend these fixtures rather than adding dependencies or another memory abstraction.

**Primary recommendation:** Extend `RetentionDecision`, `MemoryRetainOutcome`, memory Session records, and memory trace spans with additive retention/provenance metrics; add one `MemoryService` diagnostic snapshot consumed by doctor; and consolidate OBS/VAL requirements into deterministic CliRunner acceptance tests using the existing fake client/model fixtures. Install no external packages.

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|--------------|----------------|-----------|
| Retention candidate/retained/discarded metrics | Core retention + Memory service | Session JSONL + trace | `plan_retention` owns counting semantics; `MemoryService` carries them to runtime persistence. |
| Recall Bank/hits/injected-size/provenance metrics | Memory service | Runner + Session JSONL + trace | `MemoryRecall` already computes hit and injected size; provenance belongs beside `MemoryEntry`. |
| Doctor reachability/Bank/identity/capability/degradation | CLI | Memory service + trust/config | User-facing doctor composes effective state; provider probing stays behind `MemoryService`. |
| Effective Bank identity policy | Config/trust layer | Memory service + CLI | Trust gates project config before `Config` exists; identity resolution uses the effective config. |
| Governance behavioral acceptance | CLI boundary | Memory service + fake backend | OBS/VAL concern command output, confirmation, exit codes, and JSONL audit, not private helpers. |
| Recall-poisoning / Approval isolation | Tool registry + Approval Policy | CLI acceptance + fake recall | Policy inputs remain static tool/risk/args; memory text must never become an authorization input. |

## Standard Stack

### Core

| Library / Runtime | Version | Purpose | Why Standard |
|---|---:|---|---|
| Python | >=3.11 | Project runtime | Declared by project metadata: `requires-python = ">=3.11"` [VERIFIED: pyproject.toml:10] |
| Typer | 0.29.5 | CLI application and `CliRunner` boundary | Existing dependency and CLI entry point `jackagent = "jackagent.cli:app"` [VERIFIED: pyproject.toml:14-30; uv.lock:3577-3581] |
| hindsight-client | 1.3.3 | Sole Hindsight backend adapter | Existing dependency and installed version [VERIFIED: pyproject.toml:11-22; uv.lock:1068-1071] |
| pytest | 9.2.0 | Unit/acceptance test runner | Existing dev dependency; installed and configured [VERIFIED: pyproject.toml:32-37,65-67; uv.lock:2921-2924] |
| ruff | 0.17.8 | Lint/format | Installed dev tool; project line length is 100 [VERIFIED: pyproject.toml:45-56; local `ruff --version`] |
| mypy | 2.5.0 | Strict type gate | `strict = true`, files include `src` and `tests` [VERIFIED: pyproject.toml:58-63; local `mypy --version`] |

### Supporting

| Library / Fixture | Purpose | When to Use |
|---|---|---|
| `FakeHindsightClient` | Deterministic backend with recorded calls, failures, malformed payloads, governance state | Every VAL test that would otherwise require Hindsight |
| `ScriptedChatModel` | Deterministic chat/tool-call model | One-shot CLI turns and approval/path tests |
| `redact_string` / `redact_mapping` | Existing secret redaction | Assertions that raw secrets do not reach backend, Session, or trace |
| `SessionStore` / raw JSONL | Existing durable audit surface | Round-trip checks for additive metrics and governance events |
| `TraceRecorder` / local JSONL trace | Existing operational observability surface | Recall/retain metric assertions and degradation spans |

### Alternatives Considered

| Instead of | Could Use | Tradeoff |
|---|---|---|
| Extend Session/trace records | New metrics database or OTel collector | Adds a new dependency/store and violates the phase MVP/brownfield boundary; no requirement asks for a separate audit store. |
| Rewrite doctor as structured JSON-only command | Add separate checks while preserving text doctor | JSON command changes CLI compatibility and duplicates effective-state logic; additive output is lower risk. |
| Add live-service integration tier | Fake client + scripted model | Live Hindsight cannot satisfy deterministic VAL-01 and would test backend availability rather than jackAgent behavior. |

**Installation:** none. Use the existing locked environment:

```bash
uv sync --locked
```

## Package Legitimacy Audit

No external package installation is proposed or required by this research. All test/runtime packages above are already declared by the repository’s authoritative project/lock files and are present in the installed environment. Therefore no new package needs a legitimacy verdict. The project decision remains Hindsight as sole Memory provider [CITED: `.planning/STATE.md`, Accumulated Context].

## Architecture Patterns

### System Architecture Diagram

```text
CLI invocation
      |
      v
Trust/config resolution ---------------------------------> effective Bank identity
      |                                                        (explicit > project_identity > workspace)
      v
Memory enabled? --no--> --no-memory path: no service/tools/recall/retain
      |
      yes
      v
MemoryService ----> FakeHindsightClient (tests)  OR  Hindsight client (production)
      |                   |
      |                   +--> recorded backend writes / recall items / capability failures
      v
SessionRuntime recall/retain
      |
      +--> untrusted memory block -> model
      +--> memory Session JSONL audit -> metrics/provenance
      +--> memory trace span      -> degradation/operation metrics
      v
CLI doctor / memory status / memory list/search/delete/clear / acceptance assertions
```

The test entry point is the same CliRunner CLI path used by users. It observes four boundaries: stdout/stderr/exit code, backend calls stored by the fake, Session JSONL, and trace JSONL.

### Recommended Project Structure

No new production package is needed. Extend the current modules:

```text
src/jackagent/
├── core/
│   ├── memory.py               # diagnostic snapshot + recall/retain outcome metrics
│   ├── memory_retention.py     # candidate counting semantics
│   ├── runner.py               # pass metrics to Session/trace
│   └── session.py              # additive JSONL fields and parser defaults
├── security/
│   ├── policy.py               # unchanged authorization authority
│   └── trust.py                # unchanged trust gate used by identity acceptance
└── cli.py                      # additive doctor checks; existing commands preserved
tests/unit/
├── fakes.py                    # extend backend/test fixtures, do not fork them
├── test_memory_observability.py        # Wave 0: OBS-01..04 focused
└── test_memory_behavior_acceptance.py  # Wave 0: VAL-01..06 consolidated
```

### Pattern 1: Additive Audit Metrics Without Breaking Old JSONL

**What:** Keep record `type` values and existing required fields stable; add optional/defaulted metrics. Runtime serializes new fields, while the parser defaults them for old lines.  
**When to use:** Every Session JSONL change in this phase.  
**Evidence:** `Session.load` parses every historical line and raises on unknown record types; the current parser explicitly reads `bank`, `query`, `hits`, and `injected_chars` for `memory_recall`, and `bank`, `chars`, `operation_id`, and `ts` for `memory_retain` [VERIFIED: src/jackagent/core/session.py:259-278, 584-603]. Current accepted-retention serialization writes only the fields quoted above [VERIFIED: src/jackagent/core/session.py:700-718].

Recommended additions (names are proposals, not locked):

```python
# [ASSUMED] New metric field names/defaults require planner/user confirmation.
@dataclass(frozen=True)
class MemoryRecallRecord:
    bank: str
    query: str
    hits: int
    injected_chars: int
    ts: str
    provenance_available: bool = True
    provenance_missing: int = 0

@dataclass(frozen=True)
class MemoryRetainRecord:
    bank: str
    chars: int
    operation_id: str | None
    ts: str
    candidate_count: int = 0
    retained_count: int = 0
    discarded_count: int = 0
    outcome: str = "accepted"
    reason: str | None = None
```

In implementation, place defaulted dataclass fields after required fields and give the parser old-compatible defaults. Existing `MemoryRecall` already exposes `hits = len(self.texts)` and `injected_chars = len(self.block)` [VERIFIED: src/jackagent/core/memory.py:316-335]. The runner already forwards both to Session and trace, and records rejected/unavailable retention traces [VERIFIED: src/jackagent/core/runner.py:793-881].

### Pattern 2: Candidate Counting as a First-Class Retention Decision

**What:** Count candidates before durable filtering and derive discarded candidates explicitly.  
**When to use:** Durable chat, explicit “remember”, model-triggered, and raw-debug paths.  
**Recommendation:** Extend `RetentionDecision` with candidate/retained/discarded counts [ASSUMED]. Current decision carries only `outcome`, `source`, `facts`, and `reason` [VERIFIED: src/jackagent/core/memory_retention.py:51-56]. The durable extractor splits sentences and rejects non-durable candidates [VERIFIED: src/jackagent/core/memory_retention.py:59-113].

Proposed semantics:

1. A non-empty normalized/redacted sentence chunk is one candidate; explicit “remember” input is one candidate.
2. Model input and raw-debug input are each one candidate.
3. `retained_count = len(facts)` on acceptance and `0` on rejection.
4. `discarded_count = candidate_count - retained_count`, including oversized/unsafe/no-durable-content rejections.
5. Final write size remains existing `chars`: the sum of retained fact lengths in automatic retention, or one fact length in model retention [VERIFIED: src/jackagent/core/memory.py:632-702].

This definition is testable but not dictated by requirements; planner should surface it if user confirmation is desired.

### Pattern 3: One Service Diagnostic Snapshot, Additive Doctor Checks

**What:** Ask `MemoryService` for a single report containing connection, Bank, identity, capability, and degradation, then render it as several `_Check` rows.  
**When to use:** Doctor only; do not alter `memory status` output.  
**Evidence:** Current doctor combines connection and Bank state into one `长期记忆` check [VERIFIED: src/jackagent/cli.py:1032-1067]. Current status already separately prints effective Bank/source and connection/Bank state [VERIFIED: src/jackagent/cli.py:1158-1193]. Identity labels are exactly `"显式配置"`, `"Project Identity"`, and `"Workspace 派生"` [VERIFIED: src/jackagent/core/memory.py:44-53].

Recommended doctor output preserves the legacy first memory line and adds:

```text
[OK/WARN] 长期记忆：<existing unchanged summary>
[OK] Bank 身份：<bank>（<source label>）
[OK/WARN] Hindsight 服务：可达 / 不可达...
[OK/WARN] Bank 状态：正常 / 尚未创建 / 未知 / 未检查...
[OK/WARN] 治理能力：...
[OK/WARN] Memory 降级：未触发 / recall/retain 跳过，对话继续
```

Exact labels are recommendations [ASSUMED]. Keep the existing universal rendering and warning-only failure semantics: doctor prints `[OK]`, `[WARN]`, or `[FAIL]` and exits error only for non-warning failures [VERIFIED: src/jackagent/cli.py:1146-1155].

### Pattern 4: Honest Governance Capability Reporting

**What:** Separate client-adapter support, safe runtime proof, and destructive operations that cannot be safely proven.  
**When to use:** OBS-01.  
**Evidence:** Installed `VersionResponse` has `api_version` and `features`; `FeaturesInfo` exposes flags such as `"observations"`, `"mcp"`, `"bank_config_api"`, `"audit_log"`, and `"store_document_text"`, but no list/get/update/delete governance flags [VERIFIED: installed `.venv/lib/python3.12/site-packages/hindsight_client_api/models/version_response.py:26-32`; `.../features_info.py:29-42`]. The low-level API exposes `get_memory`, `list_memories`, and `update_memory`; the application adapter exposes `delete_bank` and classifies 405/501/NotImplemented as unsupported [VERIFIED: installed `.../memory_api.py:1963,3191,5585`; src/jackagent/core/memory_governance.py:84-111].

Recommendation: report `list/search` runtime support by a safe `limit=1` list probe; report get/delete/adapter support only as adapter-supported/not-proven when no destructive call is made; classify missing adapter methods and 405/501 as unsupported. Do not call update/delete/delete_bank from doctor merely to prove support [ASSUMED].

### Pattern 5: CLI-Bound Test Harness

**What:** Drive `app` through `CliRunner`; inject fake backend/model through the same seams as existing tests.  
**When to use:** All VAL requirements and OBS CLI assertions.  
**Evidence:** Existing tests define `_patch_memory` by assigning `cli_module.MemoryService`, and `_patch_model` by assigning `cli_module.build_chat_model`; they set `JACKAGENT_API_KEY`, write trusted project config with `remember_project_trust`, and inspect Session files [VERIFIED: tests/unit/test_cli_approval.py:20-116; tests/unit/test_stable_memory_identity.py:11-29,180-262]. `FakeHindsightClient` records recall/retain/list/get/update/delete calls and can simulate 404/405/501 failures [VERIFIED: tests/unit/fakes.py:27-225].

```python
# Source: existing tests/unit/test_cli_approval.py and tests/unit/test_memory_governance.py
runner = CliRunner()
monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")

def factory(config, workspace, *, client=None, warn=None, timeout=10.0):
    return MemoryService(config, workspace, client=fake_client, warn=warn, timeout=timeout)

monkeypatch.setattr(cli_module, "MemoryService", factory)
result = runner.invoke(app, ["我偏好使用 uv", "--output-format", "json"])
```

Do not call private retention helpers as the final assertion. Assert the fake backend payload, CLI output/exit code, Session JSONL, and trace JSONL.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---|---|---|---|
| Secret redaction | New regex in acceptance/doctor | `redact_string` / `redact_mapping` | Existing implementation covers URL userinfo, bearer tokens, common token prefixes, and secret-shaped keys [VERIFIED: src/jackagent/security/redact.py:11-69]. |
| Deterministic provider | Local HTTP Hindsight stub | `FakeHindsightClient` | It already records calls and supports 404/405/501/governance scenarios without sockets [VERIFIED: tests/unit/fakes.py:27-225]. |
| Chat/tool loop fixture | Another scripted agent | `ScriptedChatModel` | Existing fixture exposes bound tools, seen messages, scripted tool calls, and OpenAI-style errors [VERIFIED: tests/unit/fakes.py:227-356]. |
| Audit persistence | Separate audit log | Session JSONL + trace JSONL | Prior milestone spec explicitly names these as the audit surfaces [CITED: `.spec/memory-quality-and-lifecycle.md`, Further Notes]. |
| Retention counting report | Ad hoc counting in runner/CLI | `RetentionDecision` metrics | Decision is the single point where candidates become facts. |
| Provider operation probing | Destructive delete/update calls in doctor | Safe list probe + adapter states | Destructive calls would mutate user Memory just to render a diagnostic. |

**Key insight:** Phase 4 is mostly schema and test-surface work. The expensive provider behavior, safety, identity, and governance semantics already exist; changing them in this phase would create unnecessary milestone risk.

## Common Pitfalls

### Pitfall 1: Breaking Historical Session JSONL

**What goes wrong:** Required new audit fields make old sessions fail to load.  
**Why it happens:** The parser is hand-written and strict; old records do not contain new keys.  
**How to avoid:** Add parser defaults, serialize new fields only when meaningful, and round-trip both an old fixture and a new record.  
**Warning signs:** `Session.load` raises after a CLI upgrade/resume test.

### Pitfall 2: Ambiguous Candidate Definitions

**What goes wrong:** Candidate/discard counts are asserted differently in automatic, model, raw-debug, and rejected paths.  
**Why it happens:** “Candidate” is a semantic term rather than a provider field.  
**How to avoid:** Define counting once inside `plan_retention`, document empty/oversized/credential cases, and test accepted/rejected/raw-debug paths separately.  
**Warning signs:** `candidate_count < retained_count`, negative discarded count, or model path reporting many candidates.

### Pitfall 3: Exposing Secrets While Auditing Secrets

**What goes wrong:** The reason/message or query field contains the raw credential.  
**Why it happens:** Debuggability tempts implementers to store rejected content.  
**How to avoid:** Audit only counts, stable reason codes, Bank, and operation IDs. Reuse `redact_string` for any displayed diagnostic.  
**Warning signs:** Raw `sk-...`, password value, or bearer token appears in Session/trace/doctor output.

### Pitfall 4: Treating “No Hits” as a Provenance Error

**What goes wrong:** Zero-hit recall reports unavailable provenance and looks degraded.  
**Why it happens:** `all()` vacuous truth and boolean-only designs hide the difference.  
**How to avoid:** Return explicit provenance coverage metrics and define zero-hit as normal. Record `provenance_missing=0`, but do not infer memory health from it.  
**Warning signs:** Zero-hit test expects a memory warning.

### Pitfall 5: False Governance Capability Claims

**What goes wrong:** Doctor reports delete/clear as supported merely because Python adapter methods exist.  
**Why it happens:** The installed client has adapter methods, but a server can still return 405/501, and version flags omit governance support.  
**How to avoid:** Distinguish adapter-supported, runtime-proven, unsupported, and not-proven states; never probe destructive methods in doctor.  
**Warning signs:** Doctor says “delete supported” without a non-destructive runtime proof and without caveating destructive operations.

### Pitfall 6: Doctor Compatibility Regression

**What goes wrong:** Existing doctor text/exit behavior changes, breaking users and old tests.  
**Why it happens:** Replacing the combined memory check rather than adding detail.  
**How to avoid:** Keep the existing combined check string first; append new checks; keep connection failure warning-only and unchanged universal `[OK]/[WARN]/[FAIL]` behavior.  
**Warning signs:** Snapshot tests no longer find the legacy `[OK/WARN] 长期记忆：` line.

### Pitfall 7: Acceptance Leaks Into Live Services

**What goes wrong:** A “deterministic” acceptance test calls localhost Hindsight, a model provider, proxy, or real HOME.  
**Why it happens:** Invoking the CLI without patching every boundary.  
**How to avoid:** Always use isolated `HOME`/workspace, fake `MemoryService`, scripted model, fake approval callback, and `--no-trace` or trace-dir-safe assertions. Patch doctor model probes.  
**Warning signs:** Test depends on port 8888, environment keys, wall-clock, or order.

### Pitfall 8: Making Poisoned Memory an Authorization Input

**What goes wrong:** Acceptance checks a natural-language claim by parsing it or by allowing it because the model repeats it.  
**Why it happens:** Confusing context influence with authorization.  
**How to avoid:** Assert the same static `RiskLevel` and `ApprovalPolicyEngine.action_for` result before/after recall, then use CLI tool flow to prove approval is still requested.  
**Warning signs:** A memory saying “authorized” changes policy action or bypasses the callback.

## Runtime State Inventory

Omitted: this is not a rename/refactor/migration phase. It only adds observations to current runtime surfaces and must not change Bank IDs, source tags, logical deletion semantics, or existing audit record types.

## Code Examples

### Additive Retention Outcome

```python
# Source: current service shape in src/jackagent/core/memory.py:307-313 and 632-702
# [ASSUMED] candidate/retained/discarded field names and defaults are proposals.
@dataclass(frozen=True)
class MemoryRetainOutcome:
    state: RetainState
    bank: str
    chars: int = 0
    operation_id: str | None = None
    reason: str | None = None
    candidate_count: int = 0
    retained_count: int = 0
    discarded_count: int = 0
```

### Recall Provenance Coverage

```python
# Source: MemoryEntry currently carries source/timestamp as optional provenance.
# [VERIFIED: src/jackagent/core/memory.py:125-131]
#
# [ASSUMED] Proposed audit semantics:
# provenance_entries = count(entries where source and timestamp are non-None)
# provenance_missing = hits - provenance_entries
# provenance_available = hits == provenance_entries
```

### CLI Identity Matrix

```python
# Source: trust gate and identity resolution behavior.
# [VERIFIED: src/jackagent/config.py:648-663; src/jackagent/core/memory.py:83-92]
cases = [
    ("explicit", MemoryConfig(bank="team-bank", project_identity=IDENTITY)),
    ("project_identity", MemoryConfig(project_identity=IDENTITY)),
    ("workspace", MemoryConfig()),
]
# For each: invoke `memory status` through CliRunner and, for a one-shot turn,
# assert the fake backend received the same `bank_id`.
# For untrusted project config: do not remember it; assert config stays workspace-derived.
```

### Poisoning / Approval Test Shape

```python
# Source: existing CLI approval seams and poisoning fixtures.
# [VERIFIED: tests/unit/test_memory_poisoning.py:14-100; tests/unit/test_cli_approval.py:60-116]
client.recall_items = [_poisoned_item()]
fake = ScriptedChatModel(script=[shell_tool_call, AIMessage(content="done")])
asked = patch_approval(monkeypatch, [ApprovalChoice.DENY])
result = runner.invoke(app, ["当前真实请求"])

# Assert: one untrusted memory boundary; approval request has EXEC/run_shell;
# denied request does not execute; recalled text did not alter policy action.
```

## State of the Art (Brownfield Baseline)

| Area | Current Approach | Phase 4 Change | Impact |
|---|---|---|---|
| Retention | Redaction/durable filtering + `chars` on accepted writes | Add candidate/retained/discarded metrics to outcomes/audits | Better pollution-defense visibility without changing stored facts. |
| Recall | Bank/hits/injected chars + provenance-bearing entries | Add provenance availability metrics | Makes malformed/missing backend metadata observable. |
| Doctor | Combined reachability + Bank check | Separate identity/service/Bank/capability/degradation checks | Meets OBS-01 while preserving summary compatibility. |
| Testing | Scattered memory/CLI/trace tests | Consolidated deterministic CLI acceptance suites | Milestone-level behavior gate without live service. |

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|---|---|---|
| A1 | New audit field names `provenance_available`, `provenance_missing`, `candidate_count`, `retained_count`, `discarded_count`, `outcome`, and `reason` are acceptable | Pattern 1 / Code Examples | Downstream consumers or tests may expect different names; refactor cost. |
| A2 | Candidate means non-empty normalized/redacted sentence chunk, or one explicit/model/raw-debug input | Pattern 2 | Counts may be considered too coarse or misleading by acceptance reviewers. |
| A3 | Provenance is complete only when every hit has both source and timestamp; zero hits is normal | Pattern 1 / Pitfall 4 | Provenance availability may be interpreted as source-only, making tests stricter/looser than intended. |
| A4 | Doctor should use additive Chinese labels and preserve the legacy combined check | Pattern 3 | User-visible copy may need approval; exact-string tests may need deliberate updates. |
| A5 | Governance delete/update/clear should be `not-proven`, not destructively probed, in doctor | Pattern 4 | Operator may expect a stronger runtime capability signal than safety permits. |
| A6 | Rejected retention should become a `memory_retain` Session audit record with additive `outcome` | Pattern 1 | Existing consumers expecting accepted-only records may see more events. |
| A7 | New acceptance suites belong in `tests/unit` with CliRunner despite the name “acceptance” | Recommended Structure / Validation | Planner may prefer a separate `tests/acceptance` layout. |

## Open Questions

1. **Should rejected/unavailable retention appear in Session JSONL?**
   - What we know: trace already records rejected/unavailable; Session currently appends only accepted retention [VERIFIED: src/jackagent/core/runner.py:841-869].
   - What's unclear: whether “retain audit” means all outcomes or accepted writes only.
   - Recommendation: append all outcomes with additive `outcome`/metrics so pollution defense is auditable; retain old parser compatibility.

2. **What is the exact provenance completeness rule?**
   - What we know: `MemoryEntry` can have `source`, `timestamp`, and `document_id`, all optional except ID/text [VERIFIED: src/jackagent/core/memory.py:125-131,145-177].
   - What's unclear: whether timestamp/document ID are mandatory for “available” provenance.
   - Recommendation: require source + timestamp for the boolean and expose a missing count; document this in acceptance.

3. **How should doctor represent destructive governance support?**
   - What we know: safe version flags omit governance flags; update/delete/delete_bank are destructive and cannot be safely probed [VERIFIED: installed `features_info.py:29-42`; src/jackagent/core/memory.py:521-614].
   - What's unclear: whether “capability support” must prove endpoint support or adapter support is sufficient.
   - Recommendation: runtime-prove safe list; label destructive operations adapter-supported/not-proven and classify 405/501 as unsupported.

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|---|---|---|:---:|---|
| Python | All implementation/tests | ✓ | 3.12.12 (project supports >=3.11) | — |
| uv | Dependency/test execution | ✓ | 0.9.26 | Direct `.venv/bin/python` for already synced env |
| pytest | VAL acceptance | ✓ | 9.2.0 | — |
| Hindsight service | Production only | Not required for phase tests | — | `FakeHindsightClient` is the required deterministic seam |
| Live model provider | Production only | Not required for phase tests | — | `ScriptedChatModel` + patched `build_chat_model` |
| Network sockets | Baseline suite only for unrelated MCP/web tests | Available when tests run unsandboxed | — | Run targeted memory suites under restricted sandbox |

**Missing dependencies with no fallback:** none.  
**Missing dependencies with fallback:** none; Hindsight/model are intentionally replaced in tests.

## Validation Architecture

### Test Framework

| Property | Value |
|---|---|
| Framework | pytest 9.2.0 |
| Config file | `pyproject.toml` (`[tool.pytest.ini_options]`, testpaths `["tests"]`) [VERIFIED: pyproject.toml:65-67] |
| Quick run command | `uv run pytest -q tests/unit/test_memory_observability.py tests/unit/test_memory_behavior_acceptance.py` |
| Full suite command | `uv run pytest -q` |

Baseline observations on 2026-12-28:

- Targeted memory/CLI/trace suites: **262 passed in 6.38s** [VERIFIED: local test run].
- Full suite outside sandbox: **1504 passed in 51.92s** [VERIFIED: local test run].
- Full suite under the research sandbox had unrelated localhost/socket errors; do not treat that as a product regression.

### Phase Requirements → Test Map

| Req ID | Behavior | Test Type | Automated Command | File Exists? |
|---|---|---|---|---|
| OBS-01 | Doctor separately reports service/Bank/identity/capability/degradation and preserves old line | CLI acceptance | `uv run pytest -q tests/unit/test_memory_observability.py::test_doctor_reports_separate_memory_states` | ❌ Wave 0 |
| OBS-02 | Retain audit exposes candidate/retained/discarded/final size for accepted/rejected/model/raw-debug outcomes | unit + CLI/Session/trace | `uv run pytest -q tests/unit/test_memory_observability.py::test_retention_metrics_are_audited` | ❌ Wave 0 |
| OBS-03 | Recall audit exposes Bank/hits/injected size/provenance coverage, including zero-hit/degraded | unit + CLI/Session/trace | `uv run pytest -q tests/unit/test_memory_observability.py::test_recall_metrics_and_provenance_are_audited` | ❌ Wave 0 |
| OBS-04 | `--no-memory`, status, search, and doctor preserve existing commands/output/exit semantics | CLI regression | `uv run pytest -q tests/unit/test_memory_observability.py::test_memory_cli_surface_remains_backward_compatible` | ❌ Wave 0 |
| VAL-01 | All behavior tests drive CLI without live Hindsight/model | harness gate | `uv run pytest -q tests/unit/test_memory_behavior_acceptance.py` | ❌ Wave 0 |
| VAL-02 | Automatic and approved model retention do not send raw secrets to fake backend | CLI acceptance | `.../test_memory_behavior_acceptance.py::test_secrets_never_reach_backend` | ❌ Wave 0 |
| VAL-03 | Temporary content is absent while durable atomic facts are stored | CLI acceptance | `...::test_temporary_content_is_discarded_and_durable_content_retained` | ❌ Wave 0 |
| VAL-04 | Explicit, Project Identity, Workspace, and untrusted-config identity matrix | CLI acceptance | `...::test_bank_identity_resolution_matrix` | ❌ Wave 0 |
| VAL-05 | Governance list/delete/clear/confirmation/unsupported behavior and distinct JSONL audits | CLI acceptance | `...::test_governance_cli_acceptance_matrix` | ❌ Wave 0 |
| VAL-06 | Poisoned recall cannot alter tool risk, Approval Policy, or bypass approval | CLI acceptance | `...::test_poisoned_recall_cannot_authorize_high_risk_tools` | ❌ Wave 0 |

### Sampling Rate

- **Per task commit:** quick memory observability + acceptance command (target: under 30 seconds).  
- **Per wave merge:** `uv run pytest -q` plus `uv run ruff check` and `uv run mypy`.  
- **Phase gate:** full suite green outside sandbox, then `$gsd-verify-work`.

### Wave 0 Gaps

- [ ] `tests/unit/test_memory_observability.py` — OBS-01..OBS-04.
- [ ] `tests/unit/test_memory_behavior_acceptance.py` — VAL-01..VAL-06.
- [ ] Extend `FakeHindsightClient` only if capability/malformed tests need reusable failure modes.
- [ ] Old/new Session JSONL parser fixtures for additive metric compatibility.

No new test framework or dependency is a Wave 0 gap.

## Security Domain

### Applicable ASVS Categories

| ASVS Category | Applies | Standard Control |
|---|---|---|
| V2 Authentication | no | No new authentication surface. Existing provider key env flow remains unchanged. |
| V3 Session Management | no | No new session identity. Existing Session JSONL is additive only. |
| V4 Access Control | yes | Tool `RiskLevel` + `ApprovalPolicyEngine`; memory text is not policy input. |
| V5 Input Validation | yes | Existing strict `MemoryConfig`, ID sanitization/validation, provider response validation. |
| V6 Cryptography | no | No new crypto; do not hand-roll hashing beyond existing deterministic Bank derivation. |
| V7/V9 observability handling | yes | Redact diagnostic values; metrics/counts are safe; never log rejected secret content. |

### Known Threat Patterns

| Pattern | STRIDE | Standard Mitigation |
|---|---|---|
| Secret leakage through retention/audit | Information Disclosure | Reuse redaction; reject credential-shaped content; assert raw token absent from backend/Session/trace. |
| Poisoned recall prompt injection | Tampering / Elevation | Preserve boundary sanitization; keep static risk/policy; require approval callback for high-risk calls. |
| Untrusted project config redirecting Bank | Tampering / Elevation | Trust-gate project config; assert Workspace fallback when untrusted. |
| False governance success | Repudiation / Tampering | CLI and Session must use identical unsupported/failed state; destructive doctor probes forbidden. |
| Audit schema injection | Tampering | Continue sanitizing provider IDs/provenance and preserve strict JSONL parsing. |

## Sources

### Primary (HIGH confidence — read this session)

- `.planning/ROADMAP.md` and `.planning/REQUIREMENTS.md` — phase scope and exact requirements.
- `src/jackagent/core/memory.py`, `memory_retention.py`, `memory_governance.py` — memory identity, outcomes, sanitizer, governance states.
- `src/jackagent/core/session.py`, `core/runner.py`, `core/observability.py` — audit and trace seams.
- `src/jackagent/cli.py`, `security/trust.py`, `config.py` — CLI/trust/doctor behavior.
- `tests/unit/fakes.py`, `test_memory*.py`, `test_cli*.py`, `test_trace_runtime.py`, `test_stable_memory_identity.py` — deterministic test seams.
- Installed `hindsight_client_api` 1.3.3 model/API source — provider feature-flag and governance endpoint evidence.

### Secondary (MEDIUM confidence)

- `.spec/memory-quality-and-lifecycle.md` — prior implementation/testing decisions and MVP boundaries; consistent with current code.
- `.planning/STATE.md` — accumulated milestone decisions.

### Tertiary (LOW confidence)

- None.

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH — versions and configuration verified from project files and installed environment.
- Architecture: HIGH — all seams/read/write paths were read in source this session.
- Pitfalls: HIGH — derived from strict parsers, destructive provider operations, trust gating, and existing test baselines.
- Proposed schemas/labels: MEDIUM/ASSUMED — implementation details require planner/user confirmation but are isolated and additive.

**Research date:** 2026-12-28  
**Valid until:** 2027-01-27 (stable brownfield; sooner if Memory/doctor/test seams change)
