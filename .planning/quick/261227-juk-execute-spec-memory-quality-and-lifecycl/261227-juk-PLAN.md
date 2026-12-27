---
phase: quick-261227-juk
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - src/jackagent/config.py
  - src/jackagent/core/memory.py
  - src/jackagent/core/memory_retention.py
  - src/jackagent/core/runner.py
  - src/jackagent/tools/memory.py
  - tests/unit/test_cli.py
  - tests/unit/test_memory.py
  - tests/unit/test_registry.py
  - tests/unit/test_tools_memory.py
autonomous: true
requirements: [RET-01, RET-02, RET-03, RET-04, RET-05, SAFE-01, SAFE-02, SAFE-03, SAFE-04]
estimate:
  tokens: 36000
  raw_tokens: 36000
  tasks: 2
  confidence: low
must_haves:
  truths:
    - A normal CLI turn containing durable and temporary content sends only redacted, self-contained atomic facts to the fake Hindsight backend.
    - A normal CLI turn containing only temporary content sends no retain request.
    - An explicit remember request is retained with a normalized user provenance tag without bypassing redaction or validation.
    - Default retention excludes assistant replies; only explicit raw debug mode sends the complete redacted user-plus-assistant turn.
    - Automatic retention and hindsight_retain use one safety path for redaction, credential rejection, length limits, and source normalization.
    - hindsight_retain remains a write-risk tool governed by the existing Approval Policy.
  artifacts:
    - src/jackagent/core/memory_retention.py
    - src/jackagent/config.py
    - src/jackagent/core/memory.py
    - src/jackagent/core/runner.py
    - src/jackagent/tools/memory.py
  key_links:
    - from: src/jackagent/core/runner.py
      to: src/jackagent/core/memory.py
      via: MemoryService.retain_turn
    - from: src/jackagent/core/memory.py
      to: src/jackagent/core/memory_retention.py
      via: shared retention decision
    - from: src/jackagent/tools/memory.py
      to: src/jackagent/core/memory.py
      via: MemoryService.retain_memory
    - from: src/jackagent/tools/registry.py
      to: src/jackagent/tools/memory.py
      via: hindsight_retain write-risk registration
---

<objective>
Implement Phase 1 of `.spec/memory-quality-and-lifecycle.md`: durable, sanitized retention through both automatic and model-triggered write paths.

Purpose: users accumulate reusable project knowledge without putting raw conversations, throwaway context, secrets, or oversized unsafe content into Hindsight.
Output: a CLI-verified retention pipeline, explicit raw debug configuration, normalized provenance, and a shared safety gate for automatic and model-triggered retention.
</objective>

<execution_context>
@/Users/jackfang/.codex/gsd-core/workflows/execute-plan.md
@/Users/jackfang/.codex/gsd-core/templates/summary.md
</execution_context>

<context>
@.spec/memory-quality-and-lifecycle.md
@docs/adr/0003-hindsight-memory.md
@docs/adr/0006-memory-quality-and-lifecycle.md
@GLOSSARY.md
@src/jackagent/config.py
@src/jackagent/core/memory.py
@src/jackagent/core/runner.py
@src/jackagent/tools/memory.py
@src/jackagent/security/redact.py
@tests/unit/test_cli.py
@tests/unit/test_memory.py
@tests/unit/test_tools_memory.py
@tests/unit/fakes.py
</context>

<tasks>
<task type="tracer" tdd="true">
  <name>Task 1: Wire durable automatic retention end to end</name>
  <files>src/jackagent/config.py, src/jackagent/core/memory_retention.py, src/jackagent/core/memory.py, src/jackagent/core/runner.py, tests/unit/test_cli.py</files>
  <behavior>
    - CLI one-shot mixed turn: durable content becomes at least one self-contained atomic fact; the raw user message, assistant reply, temporary path, and code snippet do not reach FakeHindsightClient.
    - CLI one-shot temporary-only turn: FakeHindsightClient.retain_calls is empty and the turn still completes.
    - CLI one-shot explicit remember turn: the requested fact reaches FakeHindsightClient with normalized user provenance and no secret-shaped value.
    - Default durable mode: no assistant reply is part of any retained content.
    - Explicit raw debug mode: the complete redacted user-plus-assistant turn reaches FakeHindsightClient; legacy retain_ai=true remains an equivalent explicit raw debug setting.
  </behavior>
  <action>
    Extend the CLI-bound tests first, using the existing Typer runner, `_patch_memory`, `FakeHindsightClient`, and `ScriptedChatModel` patterns in `tests/unit/test_cli.py`. Assert backend-visible content and tags rather than private helper call sequences.
    Add a durable retention configuration to `MemoryConfig`: `retention_mode` accepts only `durable` or `raw_debug` and defaults to `durable`; add explicit `max_retain_chars` and `max_fact_chars` limits. Preserve `retain_ai` as a legacy raw-debug alias, reject the ambiguous combination of `retain_ai=true` with explicitly selected durable mode, and keep strict Pydantic validation and existing config-loading precedence unchanged.
    Create a cohesive retention module separate from Hindsight transport. Its public pipeline accepts turn text, retention mode, source, and limits; it redacts first, detects an explicit remember request before long-term-value heuristics, then applies deterministic candidate filtering and extracts a small bounded set of atomic facts. Accept durable preferences and project facts; reject current-task state, temporary paths, code fences/snippets, tool output, short-lived constraints, unconfirmed speculation, turn-local references, and credential-bearing content. Normalize whitespace and produce self-contained facts with a stable project/user framing; normalize provenance into `source:chat` for ordinary automatic retention, `source:user` for explicit remember requests, and `source:raw_debug` for raw debug retention. Preserve workspace tags and retain the existing normal and rejection outcomes without treating rejection as service failure.
    Update `MemoryService.retain_turn` to call this pipeline instead of `build_retain_content`, send only accepted facts to the existing `MemoryClient.retain` contract, and expose a result that distinguishes accepted, rejected, and unavailable states. Update `SessionRuntime._retain_turn` to consume that result without changing turn success, Hindsight degradation behavior, or existing read/recall behavior. Keep default retention assistant-free; raw debug mode alone may include assistant text.
  </action>
  <verify>
    <automated>.venv/bin/python -m pytest tests/unit/test_cli.py tests/unit/test_memory.py -q # [HEAD=111 EXPECT>=111]</automated>
  </verify>
  <done>Default CLI turns emit only sanitized atomic durable facts, temporary turns emit nothing, explicit remember requests are retained, and raw retention exists only through the explicit debug setting.</done>
</task>

<task type="auto" tdd="true">
  <name>Task 2: Route model-triggered retention through the shared safety gate</name>
  <files>src/jackagent/core/memory.py, src/jackagent/tools/memory.py, tests/unit/test_tools_memory.py, tests/unit/test_registry.py</files>
  <behavior>
    - Approved hindsight_retain with a durable fact reaches FakeHindsightClient once with `source:model` provenance, no duplicated or caller-controlled source tag, and the existing workspace tag.
    - Oversized hindsight_retain content returns a typed rejection payload and makes no FakeHindsightClient.retain call.
    - Content containing an API key, token, password, or credential label is rejected or redacted so no recognizable credential reaches FakeHindsightClient.
    - Hindsight unavailability remains distinguishable from content rejection and still warns as today.
    - `hindsight_retain` remains enabled as a write-risk catalog entry and existing Approval Policy behavior remains unchanged.
  </behavior>
  <action>
    Add tool-boundary tests to `tests/unit/test_tools_memory.py` using `FakeHindsightClient`; extend the existing registry assertions in `tests/unit/test_registry.py` only if needed to keep `hindsight_retain` write-risk coverage explicit. Do not add a second retention safety implementation.
    Change `MemoryService.retain_memory` to use the same retention module and limits as automatic retention, with the model as its source. Redact and validate before contacting Hindsight; reject oversized or credential-bearing content with a stable machine-readable reason, and normalize model-supplied tags without allowing them to override the canonical source. Preserve optional context and timestamp behavior.
    Update the `hindsight_retain` tool response to distinguish accepted writes, typed content rejection, and unavailable Hindsight service. Leave `TOOL_CATALOG`, tool names, tool arguments, Approval Policy, risk handling, and tool enablement unchanged.
  </action>
  <verify>
    <automated>.venv/bin/python -m pytest tests/unit/test_tools_memory.py tests/unit/test_registry.py tests/unit/test_approval_flow.py -q # [HEAD=42 EXPECT>=42]</automated>
  </verify>
  <done>Both retention entry points share redaction, credential rejection, length enforcement, provenance normalization, and explicit failure states while model writes remain approval-gated.</done>
</task>
</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| user/model → retention | User turns and model-provided hindsight_retain arguments are untrusted content before storage. |
| retention → Hindsight | Only bounded, redacted, provenance-tagged facts may cross into the persistent Memory Bank. |

## STRIDE Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261227-juk-01 | Information Disclosure | automatic and model-triggered retention | high | mitigate | Shared redaction plus credential-label rejection before every backend retain call. |
| T-261227-juk-02 | Tampering | hindsight_retain | medium | mitigate | Reject oversized and credential-bearing model content; approval remains necessary but is not treated as content validation. |
| T-261227-juk-03 | Repudiation | retention provenance | low | mitigate | Normalize chat, user, model, and raw_debug source tags before persistence. |
| T-261227-juk-SC | Tampering | npm/pip/cargo installs | high | mitigate | No package installs are planned; use the existing `hindsight-client` dependency only. |
</threat_model>

<verification>
1. `.venv/bin/python -m pytest tests/unit/test_cli.py tests/unit/test_memory.py -q [HEAD=111 EXPECT>=111]`
2. `.venv/bin/python -m pytest tests/unit/test_tools_memory.py tests/unit/test_registry.py tests/unit/test_approval_flow.py -q [HEAD=42 EXPECT>=42]`
3. `.venv/bin/ruff format --check src tests [HEAD=0 EXPECT=0]`
4. `.venv/bin/ruff check src tests [HEAD=0 EXPECT=0]`
5. `.venv/bin/mypy --strict src/jackagent/config.py src/jackagent/core/memory.py src/jackagent/core/memory_retention.py src/jackagent/core/runner.py src/jackagent/tools/memory.py tests/unit/test_cli.py tests/unit/test_memory.py tests/unit/test_tools_memory.py tests/unit/test_registry.py [HEAD=new-file EXPECT=0]`
</verification>

<success_criteria>
- The selected CLI tests prove durable versus temporary retention and raw debug behavior at the application boundary.
- Both automatic and model-triggered writes use the same retention decision and cannot send unsafe content to the fake backend.
- Existing write-risk approval behavior remains observable and unchanged.
- Targeted tests, format, lint, and strict typing on changed modules pass.
</success_criteria>

<deferred_scope>
This quick plan implements the complete first vertical slice, Phase 1 (RET-01 through RET-05 and SAFE-01 through SAFE-04). It does not silently restate the full specification as done.

Deferred to the already-defined roadmap sequence:

| Roadmap phase | Deferred requirements | Reason |
|---------------|----------------------|--------|
| Phase 2 — Stable Memory Identity | IDENT-01, IDENT-02, IDENT-03, IDENT-04 | Bank identity requires separate trusted-project configuration and fallback tests. |
| Phase 3 — Safe Recall & Governance | SAFE-05, SAFE-06, SAFE-07, GOV-01 through GOV-06 | Recall hardening and list/delete/purge governance require new Hindsight capability and CLI surfaces. |
| Phase 4 — Observability & Acceptance | OBS-01 through OBS-04, VAL-01, VAL-04, VAL-05, VAL-06 | Doctor/audit expansion, identity/governance acceptance, and poisoning defenses belong to the milestone acceptance phase. |
</deferred_scope>

<source_audit>
- GOAL: Phase 1 outcome is covered by both tasks; later roadmap goals are explicitly deferred above.
- REQ: all nine Phase 1 requirement IDs are listed in frontmatter and implemented by the tasks.
- RESEARCH: quick mode has no RESEARCH artifact; implementation constraints come from the spec, ADR-0003, ADR-0006, architecture, conventions, and testing map.
- CONTEXT: no locked D-NN decisions were supplied. Hindsight-only provider, Approval Policy, Workspace boundaries, and CLI testing seam are honored as existing project constraints.
</source_audit>

<output>
Create `.planning/quick/261227-juk-execute-spec-memory-quality-and-lifecycl/261227-juk-SUMMARY.md` when done.
</output>
