# Phase 2 Implementation Patterns

**Analysis Date:** 2026-12-27

## Scope

Phase 2 modifies the effective Memory Bank path without changing Hindsight, Approval Policy, Workspace isolation, or untrusted-memory handling. The likely implementation and test files are:

| File | Change role | Data flow |
|------|-------------|-----------|
| `src/jackagent/core/memory.py` | Modify: deterministic bank/source resolver and `MemoryService` identity owner | Strict `MemoryConfig` + workspace → `BankIdentity` → recall/retain/session rebind |
| `src/jackagent/config.py` | Modify: project-only `memory.project_identity`, strict validation, trust-gated merge | Project trust raw bytes → validated layer → merged config → memory resolver |
| `src/jackagent/security/trust.py` | Modify: prioritize and explain `memory.project_identity` in trust changes | Config diff → consequence text → trust prompt/CLI output |
| `src/jackagent/cli.py` | Modify: source-aware `memory status`; preserve existing bank behavior elsewhere | `_load_config` → `resolve_bank_with_source` → user-visible bank/source |
| `src/jackagent/mcp/manager.py` | Modify: use the same source-aware resolver for URL substitution | `Config` + workspace → effective bank ID → `{bank_id}` URL |
| `tests/unit/test_memory.py` | Extend: resolver precedence, deterministic identity, service/rebind parity | Direct pure functions + `FakeHindsightClient` |
| `tests/unit/test_config.py` | Extend: schema/project-only/trusted identity behavior | Real TOML files under `tmp_path`; no config mocks |
| `tests/unit/test_cli_trust.py` | Extend: untrusted/changed identity fallback and trust disclosure | Typer `CliRunner` + real trust store + stubbed backend service |
| `tests/unit/test_cli.py` | Extend: `memory status` source and service parity | Typer `CliRunner` + `FakeHindsightClient` |
| `tests/unit/test_mcp_manager.py` | Extend: HTTP URL receives the same identity-derived bank | Local `ThreadingHTTPServer` + real `McpManager` |

## Core Data Flow

```text
find_project_config(cwd)
  → inspect_project_trust(cwd)
  → load_config(project_trust)
      global layer
      project layer only when TrustStatus is TRUSTED or THIS_RUN
      CLI overrides
  → strict MemoryConfig
  → resolve_bank_with_source(config, workspace)
      1. nonblank bank != "auto" → explicit
      2. project_identity is not None → SHA-256 identity
      3. otherwise → SHA-256 resolved workspace
  → MemoryService / memory status / MCP URL all consume the same bank ID
```

Do not pass trust state into `MemoryService`. `load_config` is the trust boundary; the resolver receives only an already accepted `MemoryConfig`.

## Bank Resolver

**File:** `src/jackagent/core/memory.py`

**Closest existing analog:** `resolve_bank` at `src/jackagent/core/memory.py:33-38`; frozen result dataclasses such as `ConnectionStatus` and `BankStatus` at `src/jackagent/core/memory.py:79-89`.

Preserve the exact workspace algorithm:

```python
# src/jackagent/core/memory.py:21-26
AUTO_BANK_PREFIX = "jackagent-"
AUTO_BANK_HASH_CHARS = 12
```

```python
# src/jackagent/core/memory.py:33-38
def resolve_bank(bank_config: str, workspace: Path) -> str:
    value = bank_config.strip()
    if not value or value == "auto":
        digest = hashlib.sha256(str(workspace.resolve()).encode("utf-8")).hexdigest()
        return f"{AUTO_BANK_PREFIX}{digest[:AUTO_BANK_HASH_CHARS]}"
    return value
```

Recommended source-aware shape:

```python
BankSource = Literal["explicit", "project_identity", "workspace"]


@dataclass(frozen=True)
class BankIdentity:
    bank_id: str
    source: BankSource


PROJECT_IDENTITY_BANK_PREFIX = "jackagent-project-"
PROJECT_IDENTITY_HASH_CHARS = AUTO_BANK_HASH_CHARS


def resolve_bank_with_source(config: MemoryConfig, workspace: Path) -> BankIdentity:
    explicit = config.bank.strip()
    if explicit and explicit != "auto":
        return BankIdentity(explicit, "explicit")
    if config.project_identity is not None:
        digest = hashlib.sha256(config.project_identity.encode("utf-8")).hexdigest()
        bank = f"{PROJECT_IDENTITY_BANK_PREFIX}{digest[:PROJECT_IDENTITY_HASH_CHARS]}"
        return BankIdentity(bank, "project_identity")
    workspace_bank = resolve_bank("auto", workspace)
    return BankIdentity(workspace_bank, "workspace")
```

Keep `resolve_bank` as a string-only compatibility wrapper only if in-repo callers cannot move in one pass. Do not normalize, case-fold, or trim the identity when hashing it; validation owns formatting rules.

`MemoryService` stores and exposes both values:

```python
# Existing construction and rebind pattern: src/jackagent/core/memory.py:120-143
self._bank_id = resolve_bank(config.bank, self._workspace)

def rebind(self, workspace: Path) -> None:
    self._workspace = workspace.resolve()
    self._bank_id = resolve_bank(self._config.bank, self._workspace)
```

Replace both calls with `resolve_bank_with_source(self._config, self._workspace)`, retain `bank_id` as the existing public property, and add a `bank_source` or `bank_identity` read-only accessor. `recall`, `reflect`, and retain outcomes must continue to read `self._bank_id`.

## Project Identity Configuration

**File:** `src/jackagent/config.py`

**Closest existing analog:** `MemoryConfig` at `src/jackagent/config.py:367-396`; strict config models and validators throughout `src/jackagent/config.py`; `_check_project_env_passthrough` at `src/jackagent/config.py:748-757`.

Add a project-only optional identity to the existing strict model:

```python
# Existing shape: src/jackagent/config.py:367-382
class MemoryConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    enabled: bool = True
    provider: Literal["none", "hindsight"] = "hindsight"
    base_url: str = "http://localhost:8888"
    api_key_env: str = "HINDSIGHT_API_KEY"
    bank: str = "auto"
    # other fields unchanged
```

Use `project_identity: str | None = None` and a `field_validator` that accepts `None`, rejects empty or surrounding whitespace, and enforces the selected maximum length. Preserve the exact configured string bytes for hashing.

Reject identity in global and CLI layers before merge. The style analog is the existing global-only rule:

```python
# src/jackagent/config.py:748-757
def _check_project_env_passthrough(project_layer: Mapping[str, Any], source: str) -> None:
    if _nested_value(project_layer, "tools", "shell_env_passthrough") is None:
        return
    raise GlobalOnlyConfigKeyError(
        f"{source} 的 tools.shell_env_passthrough 只能写在全局配置 ~/.jackagent/config.toml，"
        # actionable Chinese explanation follows
    )
```

For identity the restriction is inverted: it is allowed only in the project layer. Add a helper such as `_check_project_only_identity(layer, source)` and invoke it for the validated global layer and CLI overrides, not for the trusted project layer. A useful typed-error precedent is `GlobalOnlyConfigKeyError` at `src/jackagent/config.py:175-177`; use a distinct error only if CLI messaging needs wording separate from ordinary `ConfigError`.

The project merge gate already provides fail-closed behavior and TOCTOU protection:

```python
# src/jackagent/config.py:629-644
trust = inspect_project_trust(base) if project_trust is None else project_trust
if trust is not None and trust.loads_config:
    if not _is_current_project(trust.path, base):
        # Why: 信任是针对某一个文件的确认，换了目录就不能拿别的项目的信任来加载配置层。
        _warn(
            f"项目配置 {trust.path} 不是当前目录 {base} 对应的项目配置，"
            "已按未信任处理，未加载。"
        )
    else:
        source = str(trust.path)
        project_layer = _validate_layer(_parse_toml(trust.raw, source), source)
        _check_project_env_passthrough(project_layer, source)
        merged = _deep_merge(merged, project_layer)
```

Untrusted or changed project bytes never become `MemoryConfig.project_identity`; the effective config falls back to global/default values. Present-but-invalid identity in a trusted layer must raise typed `ConfigError`, not silently fall back.

Update `DEFAULT_CONFIG_TOML` and the `[memory]` comments at `src/jackagent/config.py:521-531` to document `bank = "auto"`, explicit bank precedence, and project-only identity. Keep generated defaults semantically equal to `Config()` as required by `tests/unit/test_config.py::test_default_config_template_matches_defaults`.

## Trust Metadata

**File:** `src/jackagent/security/trust.py`

**Closest existing analog:** memory keys in `PRIORITY_CONFIG_KEYS` at `src/jackagent/security/trust.py:20-46` and consequences at `src/jackagent/security/trust.py:113-134`.

Add `memory.project_identity` near `memory.bank` in priority order:

```python
# Existing priority fragment: src/jackagent/security/trust.py:38-42
"memory.provider",
"memory.base_url",
"memory.bank",
"memory.auto_recall",
"memory.auto_retain",
```

Add a consequence tuple near the existing memory rows:

```python
# Existing consequence fragment: src/jackagent/security/trust.py:128-132
("memory.base_url", "长期记忆服务地址变化"),
("memory.provider", "长期记忆后端变化"),
("memory.bank", "长期记忆 Bank 变化"),
("memory.auto_recall", "是否自动检索长期记忆变化"),
```

Use a concise consequence stating that Project Identity changes Memory Bank ownership and does not apply while untrusted. Do not create a second trust store. The existing trust decision is path plus exact content:

```python
# src/jackagent/security/trust.py:90-96
@property
def loads_config(self) -> bool:
    return self.status in {TrustStatus.TRUSTED, TrustStatus.THIS_RUN}

# src/jackagent/security/trust.py:231-246
record = store.get(config_path)
if record is None:
    return ProjectTrust(config_path, TrustStatus.UNTRUSTED, raw=raw)
if record.sha256 != content_digest(raw):
    return ProjectTrust(config_path, TrustStatus.CHANGED, record.trusted_at, raw=raw)
return ProjectTrust(config_path, TrustStatus.TRUSTED, record.trusted_at, raw=raw)
```

This means a moved or cloned project remains untrusted until the user confirms the file at its new resolved path. After reconfirmation, the same identity produces the same bank. Do not make identity itself portable authorization.

## CLI Status

**File:** `src/jackagent/cli.py`

**Closest existing analog:** `memory_status` at `src/jackagent/cli.py:981-1014`; typed error mapping at `src/jackagent/cli.py:108-126`; trust discovery at `src/jackagent/cli.py:390-398`.

Current output resolves only a string:

```python
# src/jackagent/cli.py:981-994
def memory_status(ctx: typer.Context) -> None:
    config = _load_config(ctx).config
    workspace = Path.cwd()
    bank = resolve_bank(config.memory.bank, workspace)
    enabled = memory_enabled(config.memory)
    if enabled:
        typer.echo(f"长期记忆：已启用（provider = {config.memory.provider}）")
    else:
        typer.echo(f"长期记忆：未启用（provider = {config.memory.provider}）")
    typer.echo(f"服务地址：{config.memory.base_url}")
    typer.echo(f"Memory Bank：{bank}")
```

Preserve the exact `Memory Bank：` prefix and append a separate `Bank 来源：` line. Suggested source labels are `"显式配置"`, `"Project Identity"`, and `"Workspace 派生"`. Use the same resolved identity when constructing `MemoryService` in this command; do not resolve once for display and a second time inside the service unless both consume the same source-aware API.

For doctor in Phase 2, `MemoryService.bank_id` may appear unchanged in `src/jackagent/cli.py:855-890`; do not expand doctor observability beyond what is required to keep parity. The trust prompt and `config trust` change table automatically show the new identity consequence once trust metadata is updated:

```python
# src/jackagent/cli.py:683-695
changes = project_config_changes(raw=trust.raw, cli_overrides=overrides)
trusted = _remember_project_trust(trust.path, raw=trust.raw)
for line in format_config_changes(changes, cli_overrides=overrides):
    typer.echo(line)
```

## MCP URL Parity

**File:** `src/jackagent/mcp/manager.py`

**Closest existing analog:** `_resolve_url` at `src/jackagent/mcp/manager.py:273-275`.

Current substitution:

```python
def _resolve_url(self, url: str) -> str:
    bank = resolve_bank(self._config.memory.bank, self._workspace)
    return url.replace("{bank_id}", bank)
```

Replace the call with the source-aware resolver and use only `BankIdentity.bank_id` for substitution. The source is not part of the URL. Keep `McpManager` construction and workspace resolution unchanged at `src/jackagent/mcp/manager.py:60-71`.

`SessionRuntime` session switching does not need a new flow, but must continue to rebind using the service-owned identity:

```python
# src/jackagent/core/runner.py:410-419
self._boundary = self._build_boundary()
self._policy_engine.rebind(self._boundary)
if self._memory is not None:
    self._memory.rebind(self.workspace)
if self.workspace.resolve() != previous_workspace:
    self._mcp.close()
    self._mcp = McpManager(self._config, self.workspace)
```

With identity set, service rebind keeps the identity bank across workspaces. Without identity, it preserves workspace-specific banks.

## Deterministic Identity Tests

**Primary files:** `tests/unit/test_memory.py`, `tests/unit/test_config.py`, `tests/unit/test_cli_trust.py`

### Resolver and service parity

**Closest analog:** `tests/unit/test_memory.py:53-69` and `tests/unit/test_memory.py:453-481`.

```python
# tests/unit/test_memory.py:53-69
def test_resolve_bank_auto_is_deterministic_per_workspace(tmp_path: Path) -> None:
    work_a = tmp_path / "a"
    work_b = tmp_path / "b"
    work_a.mkdir()
    work_b.mkdir()

    expected_hash = hashlib.sha256(str(work_a.resolve()).encode("utf-8")).hexdigest()[:12]
    assert resolve_bank("auto", work_a) == f"jackagent-{expected_hash}"
    assert resolve_bank("auto", work_a) == resolve_bank("auto", work_a)
    assert resolve_bank("", work_a) == resolve_bank("auto", work_a)
    assert resolve_bank("   ", work_a) == resolve_bank("auto", work_a)
    assert resolve_bank("auto", work_a) != resolve_bank("auto", work_b)


def test_resolve_bank_explicit_value_is_passed_through(tmp_path: Path) -> None:
    assert resolve_bank("my-bank", tmp_path) == "my-bank"
    assert resolve_bank("  my-bank  ", tmp_path) == "my-bank"
```

Add analogous tests asserting:

- identity bank equals `"jackagent-project-" + sha256(identity).hexdigest()[:12]`;
- the same identity at two different workspaces yields the same bank;
- different identities at the same workspace yield different banks;
- explicit bank beats identity;
- absent identity yields exactly the existing workspace bank and `"workspace"` source;
- `MemoryService.bank_id` and source match `resolve_bank_with_source`;
- identity survives `MemoryService.rebind`, while no-identity rebind changes bank.

Use `FakeHindsightClient` from `tests/unit/fakes.py:25-109` and the `_service` helper at `tests/unit/test_memory.py:31-44`. Assert recorded `recall_calls` and `retain_calls` use `service.bank_id`; do not mock the resolver or trust logic.

### Strict schema and layer isolation

**Closest analog:** `tests/unit/test_config.py:27-43` and `tests/unit/test_config.py:45-77`; global-only rule test at `tests/unit/test_config_trust.py:158-185`.

```python
# tests/unit/test_config.py:27-43
def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _trust_this_run() -> ProjectTrust:
    trust = inspect_project_trust(trust_this_run=True)
    assert trust is not None and trust.status is TrustStatus.THIS_RUN
    return trust


def _trust_project() -> Path:
    trust = inspect_project_trust()
    assert trust is not None and trust.status is TrustStatus.UNTRUSTED
    return remember_project_trust(trust.path).path
```

```python
# tests/unit/test_config.py:62-77
def test_project_config_overrides_global(home_dir: Path, workdir: Path) -> None:
    _write(global_config_path(), '[model]\nname = "global-model"\ntemperature = 0.5\n')
    project = _write(workdir / ".jackagent" / "config.toml", '[model]\nname = "project-model"\n')
    assert load_config().model.name == "global-model"
    assert _trust_project() == project
    config = load_config()
    assert config.model.name == "project-model"
    assert config.model.temperature == 0.5


def test_cli_overrides_take_highest_precedence(home_dir: Path, workdir: Path) -> None:
    _write(global_config_path(), '[model]\nname = "global-model"\n')
    _write(workdir / ".jackagent" / "config.toml", '[model]\nname = "project-model"\n')
    _trust_project()
    config = load_config(cli_overrides={"model": {"name": "cli-model"}})
    assert config.model.name == "cli-model"
```

Add direct `MemoryConfig` validation cases for valid identity, `None`, empty, surrounding whitespace, and over-length values. Add `load_config` cases proving:

- trusted project identity loads;
- global identity fails with a project-only explanation;
- CLI identity fails before it can affect `MemoryConfig`;
- malformed trusted identity raises `ConfigError` with the project path and `memory.project_identity`;
- untrusted or changed identity bytes leave the effective config equal to defaults/global.

### Movement and clone lifecycle

**Closest analog:** `tests/unit/test_config_trust.py:45-110`; keep tests there or mirror the lifecycle into `tests/unit/test_config.py`.

```python
# tests/unit/test_config_trust.py:45-83
def test_project_config_skipped_when_untrusted(workdir: Path) -> None:
    _project_config(workdir)
    trust = inspect_project_trust()
    assert trust.status is TrustStatus.UNTRUSTED
    assert trust.loads_config is False
    assert load_config() == Config()


def test_trusted_project_config_requires_reconfirmation_after_change(workdir: Path) -> None:
    path = _project_config(workdir)
    remember_project_trust(path)
    path.write_text('[model]\nname = "changed-model"\n', encoding="utf-8")
    trust = inspect_project_trust()
    assert trust.status is TrustStatus.CHANGED
    assert load_config() == Config()
    remember_project_trust(path)
    assert load_config().model.name == "changed-model"
```

Create two sibling directories under `tmp_path`, write the same identity-bearing project config into each, and assert the second is a workspace fallback until `remember_project_trust` confirms it. After confirmation, assert both resolve to the same identity bank. Also test a moved directory: trust at the old path must not activate the config at the new path until reconfirmation.

### Untrusted CLI fallback

**Closest analog:** `tests/unit/test_cli_trust.py:43-78`, `tests/unit/test_cli_trust.py:141-230`, and `tests/unit/test_cli_trust.py:548-587`.

Update the stub to derive both bank ID and source from the production resolver:

```python
# tests/unit/test_cli_trust.py:53-78
class _StubMemoryService:
    def __init__(self, config: MemoryConfig, workspace: Path, **_kwargs: Any) -> None:
        self.config = config
        self.workspace = workspace
        self.bank_id = resolve_bank(config.bank, workspace)

    def probe(self) -> bool:
        return False


@pytest.fixture(autouse=True)
def stub_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli_module, "MemoryService", _StubMemoryService)
```

Use this interaction pattern for untrusted, this-run, changed, and remembered configurations:

```python
# tests/unit/test_cli_trust.py:141-159
def test_interactive_remember_applies_project_config_and_writes_store(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    project = _project_config(workdir, PROJECT_MODEL_CONFIG)
    _interactive(monkeypatch)
    result, recorded = _run_one_shot(monkeypatch, input="3\n")
    assert result.exit_code == 0, result.output
    assert recorded == ["project-model"]
    assert "[项目配置] 发现项目级配置，加载前需要确认：" in result.stderr
    trust = inspect_project_trust()
    assert trust is not None and trust.status is TrustStatus.TRUSTED


# tests/unit/test_cli_trust.py:216-230
def test_interactive_changed_project_config_requires_confirmation_again(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    project = _project_config(workdir, PROJECT_MODEL_CONFIG)
    remember_project_trust(project)
    project.write_text(PROJECT_MODEL_CONFIG + '[agent]\nmode = "code"\n', encoding="utf-8")
    result, recorded = _run_one_shot(monkeypatch, input="1\n")
    assert recorded == ["deepseek-chat"]
    assert "状态：上次信任后改过" in result.stderr
    assert f"项目配置 {project} 在上次信任后有改动，本次已忽略" in result.stderr
```

Write an untrusted project config containing an attacker-selected explicit bank and a project identity. Invoke `memory status` without confirmation and assert:

- effective bank remains the workspace bank;
- source label is Workspace 派生;
- neither attacker bank nor identity bank appears;
- the standard untrusted-config warning remains;
- no `trusted_projects.json` is written.

Then confirm the same bytes and assert the identity bank/source appears. Add a `config trust` test asserting the displayed change includes `memory.project_identity` and its ownership consequence.

### CLI status source

**Closest analog:** `tests/unit/test_cli.py:74-97` and `tests/unit/test_cli.py:1344-1379`.

```python
# tests/unit/test_cli.py:74-97
def _patch_memory(monkeypatch: pytest.MonkeyPatch, fake_client: FakeHindsightClient) -> None:
    def factory(
        config: MemoryConfig,
        workspace: Path,
        *,
        client: Any = None,
        warn: Any = None,
        timeout: float = 10.0,
    ) -> MemoryService:
        return MemoryService(config, workspace, client=fake_client, warn=warn, timeout=timeout)

    monkeypatch.setattr(cli_module, "MemoryService", factory)


def _write_trusted(path: Path, text: str) -> Path:
    written = _write(path, text)
    remember_project_trust(written)
    return written
```

```python
# tests/unit/test_cli.py:1344-1358
def test_memory_status_connected_reports_version_and_bank(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    fake_client = FakeHindsightClient()
    fake_client.version = "1.2.3"
    _patch_memory(monkeypatch, fake_client)
    result = runner.invoke(app, ["memory", "status"])
    assert result.exit_code == 0
    bank = resolve_bank("auto", workdir)
    assert f"Memory Bank：{bank}" in result.stdout
    assert f"Bank 状态：正常（{bank}）" in result.stdout
    assert fake_client.closed is True
```

Extend these tests to assert the source label for workspace, explicit, and trusted identity cases. Use `FakeHindsightClient`, not network I/O.

### MCP parity

**Closest analog:** `tests/unit/test_mcp_manager.py:279-338`.

```python
# tests/unit/test_mcp_manager.py:311-338
config = _config(
    {
        "hindsight": {
            "transport": "streamable_http",
            "url": f"http://127.0.0.1:{port}/mcp/{{bank_id}}/",
        }
    }
)
manager = McpManager(config, workdir, warn=warnings.append)
try:
    assert manager.load_tools() == []
finally:
    manager.close()
expected_path = f"/mcp/{resolve_bank('auto', workdir)}/"
assert captured
assert all(path == expected_path for path, _auth, _missing in captured)
```

Add an identity-based `MemoryConfig` case and assert the captured URL uses `resolve_bank_with_source(...).bank_id`. Continue closing the manager and HTTP server in `finally`.

## Safety Invariants

- Explicit bank precedence is absolute: nonblank `bank != "auto"` wins over identity.
- Only `TRUSTED` and `THIS_RUN` project bytes may populate `project_identity`.
- Untrusted and changed project configurations fall back safely; malformed trusted configurations fail closed.
- Global and CLI layers must never set Project Identity.
- The workspace fallback constants, `Path.resolve()`, UTF-8 hashing, prefix, and 12-character digest remain unchanged.
- One resolver feeds runtime, CLI status, and MCP; never derive the bank independently in consumers.
- No migration from an existing workspace bank to an identity bank; explicit bank configuration is the user-directed continuity mechanism.

## Validation Commands

```bash
.venv/bin/python -m pytest tests/unit/test_memory.py -k resolve_bank -q
.venv/bin/python -m pytest tests/unit/test_config.py tests/unit/test_config_trust.py -q
.venv/bin/python -m pytest tests/unit/test_cli_trust.py -q
.venv/bin/python -m pytest tests/unit/test_cli.py tests/unit/test_mcp_manager.py -q
.venv/bin/ruff check src tests
.venv/bin/ruff format --check src tests
.venv/bin/mypy
```

---

*Pattern mapping: 2026-12-27*
