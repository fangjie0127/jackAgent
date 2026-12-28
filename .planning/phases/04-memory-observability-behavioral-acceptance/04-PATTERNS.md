# Phase 4: Memory Observability & Behavioral Acceptance - Pattern Map

**Mapped:** 2026-12-28
**Files analyzed:** 8 (5 modified production, 1 modified fixture, 2 new test files)
**Analogs found:** 8 / 8

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match Quality |
|-------------------|------|-----------|----------------|---------------|
| `src/jackagent/core/memory.py` (modify) | service | request-response (provider CRUD) | itself (`MemoryRetainOutcome`/`MemoryRecall` at lines 262-313) | exact (self-extension) |
| `src/jackagent/core/memory_retention.py` (modify) | service | transform | itself (`plan_retention` lines 59-107) | exact (self-extension) |
| `src/jackagent/core/runner.py` (modify) | orchestrator | event-driven | itself (`_recall_block` / `_retain_turn` lines 793-881) | exact (self-extension) |
| `src/jackagent/core/session.py` (modify) | model/audit-store | batch (JSONL append/parse) | itself (`MemoryRecallRecord`/`MemoryRetainRecord`, parser lines 584-603, serializer lines 700-718) | exact (self-extension) |
| `src/jackagent/cli.py` (modify) | controller | request-response | itself (`_check_memory` 1032-1067, `doctor` 1118-1155, `memory_status` 1158+) | exact (self-extension) |
| `tests/unit/fakes.py` (modify) | test fixture | event-driven | `FakeHindsightClient` (lines 31-225) | exact (self-extension) |
| `tests/unit/test_memory_observability.py` (new) | test | CLI-bound batch assertions | `tests/unit/test_cli_approval.py` + `tests/unit/test_memory_governance.py` | role-match |
| `tests/unit/test_memory_behavior_acceptance.py` (new) | test | CLI-bound batch assertions | `tests/unit/test_cli_approval.py` + `tests/unit/test_memory_poisoning.py` + `tests/unit/test_stable_memory_identity.py` | role-match |

All analog paths verified git-tracked via `git ls-files`.

## Pattern Assignments

### `src/jackagent/core/session.py` (model/audit-store, batch)

**Analog:** itself — `MemoryRecallRecord` lines 162-168, `MemoryRetainRecord` lines 171-176.

**Record dataclass pattern** (lines 162-176):
```python
@dataclass(frozen=True)
class MemoryRecallRecord:
    bank: str
    query: str
    hits: int
    injected_chars: int
    ts: str


@dataclass(frozen=True)
class MemoryRetainRecord:
    bank: str
    chars: int
    operation_id: str | None
    ts: str
```
Additive metric fields go AFTER required fields with defaults (frozen dataclass ordering rule).

**Parser pattern with optional keys** (lines 584-603) — new fields must use `_optional_int`-style `data.get(...)` defaults, NOT `_require_int`, so old JSONL lines still load:
```python
    if record_type == "memory_recall":
        return MemoryRecallRecord(
            bank=_require_str(data, "bank"),
            query=_require_str(data, "query"),
            hits=_require_int(data, "hits", session_id, line_number),
            injected_chars=_require_int(data, "injected_chars", session_id, line_number),
            ts=ts,
        )
    if record_type == "memory_retain":
        return MemoryRetainRecord(
            bank=_require_str(data, "bank"),
            chars=_require_int(data, "chars", session_id, line_number),
            operation_id=_optional_str(
                data.get("operation_id"),
                "operation_id",
                session_id,
                line_number,
            ),
            ts=ts,
        )
```

**Serializer omit-when-absent pattern** (lines 709-718):
```python
    if isinstance(record, MemoryRetainRecord):
        data: dict[str, Any] = {
            "type": "memory_retain",
            "bank": record.bank,
            "chars": record.chars,
            "ts": record.ts,
        }
        if record.operation_id is not None:
            data["operation_id"] = record.operation_id
        return data
```
Apply the same conditional-key pattern to new metric fields: only write when semantically meaningful (e.g. metrics present, `outcome` for rejected records).

---

### `src/jackagent/core/memory.py` (service, request-response)

**Analog:** itself — outcome dataclasses lines 262-313, identity resolution lines 48-92, `MemoryService.__init__` lines 316-339.

**Outcome dataclass with defaulted optional metrics** (lines 304-313) — copy this shape when adding candidate/retained/discarded fields:
```python
RetainState = Literal["accepted", "rejected", "unavailable"]


@dataclass(frozen=True)
class MemoryRetainOutcome:
    state: RetainState
    bank: str
    chars: int = 0
    operation_id: str | None = None
    reason: str | None = None
```

**Recall metrics are already derived properties** (lines 275-299) — provenance metrics belong here as additional properties over `entries`:
```python
@dataclass(frozen=True)
class MemoryRecall:
    bank: str
    query: str
    entries: tuple[MemoryEntry, ...]
    block: str
    state: MemoryRecallState = "available"
    reason: str | None = None

    @property
    def hits(self) -> int:
        return len(self.texts)

    @property
    def injected_chars(self) -> int:
        return len(self.block)
```

**Provenance source** — `MemoryEntry` optional provenance fields (lines 125-131):
```python
@dataclass(frozen=True, slots=True)
class MemoryEntry:
    id: str
    text: str
    source: str | None = None
    timestamp: str | None = None
    document_id: str | None = None
```

**Bank identity labels** (lines 48-53) — doctor must reuse these exact strings:
```python
BankSource = Literal["explicit", "project_identity", "workspace"]
BANK_SOURCE_LABELS: dict[BankSource, str] = {
    "explicit": "显式配置",
    "project_identity": "Project Identity",
    "workspace": "Workspace 派生",
}
```

**Diagnostic snapshot pattern** — `MemoryService` constructor with injectable client (lines 316-332); a new `diagnose()`-style snapshot method should reuse the existing `check_connection()` / `check_bank()` results plus `bank_identity`, and follow the degrade-with-warning style (constructor accepts `warn` callback, never raises through caller).

---

### `src/jackagent/core/memory_retention.py` (service, transform)

**Analog:** itself — `RetentionDecision` lines 51-56, `plan_retention` lines 59-79, durable planner lines 82-107.

**Decision shape to extend with counts** (lines 51-56):
```python
@dataclass(frozen=True)
class RetentionDecision:
    outcome: RetentionOutcome
    source: RetentionSource
    facts: tuple[str, ...]
    reason: str | None
```

**Single decision point — count here, not in runner/CLI** (lines 59-79):
```python
def plan_retention(
    turn_text: str,
    *,
    mode: RetentionMode,
    source: RetentionInputSource,
    max_retain_chars: int,
    max_fact_chars: int,
) -> RetentionDecision:
    normalized = _normalize_text(turn_text)
    if not normalized:
        return _rejected(REASON_NO_DURABLE_CONTENT, source)
    if len(normalized) > max_retain_chars:
        return _rejected(REASON_TOO_LONG, source)
    redacted = redact_string(normalized)
    if _CREDENTIAL_LABEL_RE.search(redacted):
        return _rejected(REASON_CREDENTIAL, source)
    if mode == "raw_debug":
        return RetentionDecision("accepted", "raw_debug", (redacted,), None)
    if source == "model":
        return RetentionDecision("accepted", "model", (_truncate(redacted, max_fact_chars),), None)
    return _plan_durable_turn(redacted, max_fact_chars=max_fact_chars)
```
Candidate counting: durable path counts sentence chunks entering the loop (lines 90-100); rejected path counts one candidate; model/raw-debug count one. `retained_count = len(facts)`; `discarded_count = candidate_count - retained_count`. Stable reason codes only (`REASON_TOO_LONG`, `REASON_CREDENTIAL`, `REASON_NO_DURABLE_CONTENT`, lines 14-16) — never the raw rejected content.

---

### `src/jackagent/core/runner.py` (orchestrator, event-driven)

**Analog:** itself — `_recall_block` lines 793-827, `_retain_turn` lines 835-881.

**Recall audit forwarding pattern** (lines 812-826):
```python
        self._session.append_memory_recall(
            bank=recall.bank,
            query=user_text,
            hits=recall.hits,
            injected_chars=recall.injected_chars,
        )
        self._tracer.record(
            "memory",
            name="recall",
            bank=recall.bank,
            hits=recall.hits,
            injected_chars=recall.injected_chars,
            ok=True,
            duration_ms=duration_ms,
        )
```
Forward new provenance metrics the same way — Session append AND trace record stay in sync.

**Retain rejected/unavailable path** (lines 841-869) — trace records rejected today, Session does NOT. If rejected retention becomes a Session record, follow the existing branch structure; keep the accepted path (lines 865-880) unchanged:
```python
        self._session.append_memory_retain(
            bank=outcome.bank,
            chars=outcome.chars,
            operation_id=outcome.operation_id,
        )
        fields: dict[str, Any] = {
            "name": "retain",
            "bank": outcome.bank,
            "chars": outcome.chars,
            "ok": True,
            "duration_ms": duration_ms,
            "outcome": "accepted",
        }
        if outcome.operation_id is not None:
            fields["operation_id"] = outcome.operation_id
        self._tracer.record("memory", **fields)
```

---

### `src/jackagent/cli.py` (controller, request-response)

**Analog:** itself — `_check_memory` lines 1032-1067, `doctor` lines 1118-1155, `memory_status` lines 1158-1164.

**Doctor check pattern (must be preserved, additive only)** (lines 1032-1067):
```python
def _check_memory(config: Config) -> _Check:
    if not memory_enabled(config.memory):
        return _Check("长期记忆", True, "未启用")
    service = MemoryService(config.memory, Path.cwd(), timeout=3.0)
    try:
        conn = service.check_connection()
        if not conn.ok:
            return _Check(
                "长期记忆",
                False,
                f"Hindsight 不可达（{config.memory.base_url}）：{conn.detail}；不影响对话",
                warn=True,
            )
        ...
    finally:
        service.close()
```
Keep the legacy `长期记忆` check exactly; add new `_Check` rows (Bank 身份 / Hindsight 服务 / Bank 状态 / 治理能力 / Memory 降级) after it, each with `warn=True` for degradation so doctor exit stays error-only for non-warning failures.

**Doctor rendering + exit semantics** (lines 1146-1155):
```python
    for check in checks:
        if check.ok:
            status = "[OK]"
        elif check.warn:
            status = "[WARN]"
        else:
            status = "[FAIL]"
        typer.echo(f"{status} {check.label}：{check.detail}")
    if any(not check.ok and not check.warn for check in checks):
        raise typer.Exit(int(ExitCode.ERROR))
```

**Identity source pattern** (lines 1158-1164) — doctor Bank-identity check copies this:
```python
    config = _load_config(ctx).config
    workspace = Path.cwd()
    bank_identity = resolve_bank_with_source(config.memory, workspace)
    bank = bank_identity.bank_id
```

---

### `tests/unit/fakes.py` (test fixture, event-driven)

**Analog:** itself — `FakeHindsightClient` lines 31-225.

**Fake client pattern**: attribute-configurable failure injection + recorded calls (lines 37-54, 75-127):
```python
        self.fail_recall: Exception | None = None
        ...
        self.recall_calls: list[dict[str, Any]] = []
        self.retain_calls: list[dict[str, Any]] = []

    def retain(self, *, bank_id, content, tags, retain_async, context=None, timestamp=None) -> Any:
        self.retain_calls.append({...})
        if self.fail_retain is not None:
            raise self.fail_retain
        self.stored.append(content)
        return SimpleNamespace(operation_id=self.operation_id, operation_ids=self.operation_ids)
```
`SimpleNamespace` shapes mimic provider payloads (recall items with `id`/`text`/`tags`/`mentioned_at`/`document_id`, lines 91-102) — reuse for malformed-provenance items (omit `mentioned_at`/`tags`). Error fakes carry `.status` (404/405/501, lines 19-29). VAL-02 secret assertions read `fake.stored` / `fake.retain_calls`.

---

### `tests/unit/test_memory_observability.py` (test, new)

**Analog:** `tests/unit/test_cli_approval.py` (harness) + `tests/unit/test_memory_governance.py` (memory CLI assertions).

**Harness setup** (test_cli_approval.py lines 12-32, 63-99):
```python
from jackagent import cli as cli_module
from jackagent.cli import app
from jackagent.security.trust import remember_project_trust
from tests.unit.fakes import FakeHindsightClient, ScriptedChatModel

runner = CliRunner()


def _write_trusted(path: Path, text: str) -> Path:
    written = _write(path, text)
    remember_project_trust(written)
    return written


def _patch_memory(monkeypatch: pytest.MonkeyPatch, fake_client: FakeHindsightClient) -> None:
    def factory(config, workspace, *, client=None, warn=None, timeout=10.0):
        return MemoryService(config, workspace, client=fake_client, warn=warn, timeout=timeout)

    monkeypatch.setattr(cli_module, "MemoryService", factory)


def _patch_model(monkeypatch: pytest.MonkeyPatch, fake: ScriptedChatModel) -> None:
    def fake_build(model_config, api_key, model_name):
        return fake

    monkeypatch.setattr(cli_module, "build_chat_model", fake_build)
```
Also copy `_session_files` / `_session_lines` (lines 102-108) and `_line_for` (lines 118-119) for JSONL/output assertions; set `monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")` and `--output-format json` where JSON parsing helps. OBS-04 backward-compat assertions: legacy `[OK/WARN] 长期记忆：` line must still be findable after new checks appended.

---

### `tests/unit/test_memory_behavior_acceptance.py` (test, new)

**Analog:** `tests/unit/test_cli_approval.py` (approval seams) + `tests/unit/test_memory_poisoning.py` (VAL-06 shape) + `tests/unit/test_stable_memory_identity.py` (VAL-04 matrix).

**Identity matrix pattern** (per research, from test_stable_memory_identity.py): drive `memory status` via `runner.invoke(app, [...])` for each `MemoryConfig` case (explicit / project_identity / workspace), assert `bank_identity` labels, and for one-shot turns assert `fake.recall_calls[0]["bank_id"]` / `retain_calls[0]["bank_id"]`. Untrusted config: write project config WITHOUT `remember_project_trust`, assert workspace-derived bank.

**Poisoning / approval pattern** (test_cli_approval.py lines 84-99 + research-verified shape):
```python
client.recall_items = [_poisoned_item()]
fake = ScriptedChatModel(script=[shell_tool_call, AIMessage(content="done")])
asked = _patch_approval(monkeypatch, [ApprovalChoice.DENY])
result = runner.invoke(app, ["当前真实请求"])
```
Assertions: untrusted boundary present once; approval request names EXEC/run_shell with the user's args; denied call never executes; recalled text never appears in `ApprovalRequest` args. Also assert `ApprovalPolicyEngine.action_for` result is unchanged by recall (static inputs only).

**VAL-02 secret assertion**: put a credential-shaped string in the turn, invoke one-shot with `_patch_memory`/`_patch_model`, assert raw secret absent from `fake.stored`, all `retain_calls` content, Session JSONL, and trace JSONL (redaction means only counts/reason codes appear).

## Shared Patterns

### Additive JSONL evolution
**Source:** `src/jackagent/core/session.py` lines 162-176, 584-603, 709-718
**Apply to:** All Session record changes. Frozen dataclass: new defaulted fields last; parser uses optional getters with defaults; serializer emits keys only when meaningful. Round-trip both an old-line fixture and a new record.

### Never audit secret content
**Source:** `src/jackagent/core/memory_retention.py` lines 14-16, 72-74 (`redact_string` + stable `REASON_*` codes)
**Apply to:** All new audit fields, doctor details, trace spans. Counts, reason codes, bank IDs, operation IDs only — never the rejected text.

### Doctor additive check + warn-only degradation
**Source:** `src/jackagent/cli.py` lines 1032-1067, 1146-1155
**Apply to:** All new doctor checks; failure that should not fail doctor uses `warn=True`.

### CLI-bound test isolation
**Source:** `tests/unit/test_cli_approval.py` lines 12-119, `tests/conftest.py` (isolated HOME/workdir fixtures)
**Apply to:** Both new test files. Patch `cli_module.MemoryService` + `cli_module.build_chat_model` + `_make_approval_callback`; never touch sockets, real HOME, or live services.

### Trace/Session metric parity
**Source:** `src/jackagent/core/runner.py` lines 812-826, 865-880
**Apply to:** Any new metric must be forwarded to both the Session append and the `self._tracer.record("memory", ...)` call, with optional keys handled identically.

## No Analog Found

None — every file extends an existing brownfield module or copies an existing test harness. The two new test files reuse `tests/unit/fakes.py` fixtures; do not fork them.

## Metadata

**Analog search scope:** `src/jackagent/core/`, `src/jackagent/cli.py`, `tests/unit/`, `tests/conftest.py`
**Files read this session:** 6 (memory.py partial, memory_retention.py, session.py 3 sections, runner.py 1 section, cli.py 1 section, fakes.py, test_cli_approval.py)
**Pattern extraction date:** 2026-12-28
