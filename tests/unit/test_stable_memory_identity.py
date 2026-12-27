from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from jackagent import cli as cli_module
from jackagent.cli import app
from jackagent.config import (
    Config,
    ConfigError,
    GlobalOnlyConfigKeyError,
    MemoryConfig,
    load_config,
)
from jackagent.core.memory import (
    PROJECT_IDENTITY_BANK_PREFIX,
    BankStatus,
    ConnectionStatus,
    MemoryService,
    resolve_bank,
    resolve_bank_with_source,
)
from jackagent.mcp import McpManager
from jackagent.security.trust import remember_project_trust
from tests.unit.fakes import FakeHindsightClient

runner = CliRunner()
IDENTITY = "team/shared-project"
ATTACKER_BANK = "attacker-bank"
ATTACKER_IDENTITY = "attacker-identity"


def _noop(_message: str) -> None:
    return None


def _expected_identity_bank(identity: str) -> str:
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return f"{PROJECT_IDENTITY_BANK_PREFIX}{digest[:12]}"


def test_explicit_bank_beats_project_identity_and_workspace(tmp_path: Path) -> None:
    config = MemoryConfig(bank="team-bank", project_identity=IDENTITY)

    identity = resolve_bank_with_source(config, tmp_path)

    assert identity.bank_id == "team-bank"
    assert identity.source == "explicit"
    client = FakeHindsightClient()
    service = MemoryService(config, tmp_path, client=client, warn=_noop)
    assert service.bank_id == "team-bank"
    assert service.bank_identity.bank_id == "team-bank"
    assert service.bank_identity.source == "explicit"


def test_project_identity_bank_is_stable_across_resolved_paths_and_rebind(tmp_path: Path) -> None:
    config = MemoryConfig(project_identity=IDENTITY)
    original = tmp_path / "original"
    original.mkdir()
    moved = tmp_path / "moved" / "deeper"
    moved.mkdir(parents=True)

    at_original = resolve_bank_with_source(config, original)
    at_moved = resolve_bank_with_source(config, moved)

    expected = _expected_identity_bank(IDENTITY)
    assert at_original.bank_id == expected
    assert at_original.source == "project_identity"
    assert at_moved == at_original
    client = FakeHindsightClient()
    service = MemoryService(config, original, client=client, warn=_noop)
    assert service.bank_id == expected
    assert service.bank_identity == at_original
    service.rebind(moved)
    assert service.bank_identity == at_original
    assert service.bank_id == expected
    other = resolve_bank_with_source(MemoryConfig(project_identity="other"), original)
    assert other.bank_id != expected
    assert other.source == "project_identity"


def test_missing_or_blank_identity_preserves_workspace_bank(tmp_path: Path) -> None:
    workspace_bank = resolve_bank("auto", tmp_path)
    configs = [
        MemoryConfig(),
        MemoryConfig(project_identity=None),
        MemoryConfig(bank="   "),
    ]

    for config in configs:
        identity = resolve_bank_with_source(config, tmp_path)
        assert identity.bank_id == workspace_bank
        assert identity.source == "workspace"

    blank_schema_rejects = MemoryConfig.model_construct(bank="auto", project_identity="   ")
    blank_identity = resolve_bank_with_source(blank_schema_rejects, tmp_path)
    assert blank_identity.bank_id == workspace_bank
    assert blank_identity.source == "workspace"


def test_project_identity_schema_is_project_only_and_fail_closed(
    tmp_path: Path, home_dir: Path
) -> None:
    assert MemoryConfig().project_identity is None
    assert MemoryConfig(project_identity=IDENTITY).project_identity == IDENTITY
    max_length_identity = MemoryConfig(project_identity="x" * 256).project_identity
    assert max_length_identity is not None
    assert len(max_length_identity) == 256
    with pytest.raises(ValueError):
        MemoryConfig(project_identity="")
    with pytest.raises(ValueError):
        MemoryConfig(project_identity="   ")
    with pytest.raises(ValueError):
        MemoryConfig(project_identity=" x")
    with pytest.raises(ValueError):
        MemoryConfig(project_identity="x ")
    with pytest.raises(ValueError):
        MemoryConfig(project_identity="x" * 257)

    global_path = home_dir / ".jackagent" / "config.toml"
    global_path.parent.mkdir(parents=True, exist_ok=True)
    global_path.write_text('[memory]\nproject_identity = "global-identity"\n', encoding="utf-8")
    with pytest.raises(GlobalOnlyConfigKeyError):
        load_config(tmp_path)

    with pytest.raises(GlobalOnlyConfigKeyError):
        load_config(tmp_path, {"memory": {"project_identity": "cli-identity"}})

    global_path.write_text("", encoding="utf-8")
    project = tmp_path / ".jackagent" / "config.toml"
    project.parent.mkdir(parents=True, exist_ok=True)
    project.write_text(f'[memory]\nproject_identity = "{IDENTITY}"\n', encoding="utf-8")
    remember_project_trust(project)
    config = load_config(tmp_path)
    assert config.memory.project_identity == IDENTITY
    assert resolve_bank_with_source(config.memory, tmp_path).source == "project_identity"


@pytest.mark.parametrize(
    "identity",
    [
        "\x1b[31mred",
        "line1\nline2",
        "line1\rline2",
        "line1\tline2",
        "zero\u200bwidth",
    ],
    ids=["ansi_escape", "newline", "carriage_return", "tab", "zero_width"],
)
def test_project_identity_rejects_nonprintable_characters(tmp_path: Path, identity: str) -> None:
    with pytest.raises(ValueError, match="不可打印"):
        MemoryConfig(project_identity=identity)

    project = tmp_path / ".jackagent" / "config.toml"
    project.parent.mkdir(parents=True, exist_ok=True)
    identity_literal = json.dumps(identity, ensure_ascii=True)
    project.write_text(f"[memory]\nproject_identity = {identity_literal}\n", encoding="utf-8")
    remember_project_trust(project)

    with pytest.raises(ConfigError):
        load_config(tmp_path)


def test_untrusted_identity_config_does_not_populate_memory_config(workdir: Path) -> None:
    project = workdir / ".jackagent" / "config.toml"
    project.parent.mkdir(parents=True, exist_ok=True)
    project.write_text(
        f'[memory]\nbank = "{ATTACKER_BANK}"\nproject_identity = "{ATTACKER_IDENTITY}"\n',
        encoding="utf-8",
    )
    workspace_bank = resolve_bank("auto", workdir)
    attacker_identity_bank = _expected_identity_bank(ATTACKER_IDENTITY)

    config = load_config(workdir)

    assert config.memory.bank == "auto"
    assert config.memory.project_identity is None
    identity = resolve_bank_with_source(config.memory, workdir)
    assert identity.bank_id == workspace_bank
    assert identity.source == "workspace"
    assert identity.bank_id != ATTACKER_BANK
    assert identity.bank_id != attacker_identity_bank

    remember_project_trust(project)
    accepted = load_config(workdir)
    assert accepted.memory.project_identity == ATTACKER_IDENTITY
    accepted_identity = resolve_bank_with_source(accepted.memory, workdir)
    assert accepted_identity.bank_id == ATTACKER_BANK
    assert accepted_identity.source == "explicit"

    identity_project = workdir / ".jackagent" / "config.toml"
    identity_project.write_text(
        f'[memory]\nproject_identity = "{ATTACKER_IDENTITY}"\n', encoding="utf-8"
    )
    remember_project_trust(identity_project)
    identity_config = load_config(workdir)
    identity_result = resolve_bank_with_source(identity_config.memory, workdir)
    assert identity_result.bank_id == attacker_identity_bank
    assert identity_result.source == "project_identity"


class _StubMemoryService:
    def __init__(self, config: MemoryConfig, workspace: Path, **_kwargs: Any) -> None:
        self.bank_identity = resolve_bank_with_source(config, workspace)
        self.bank_id = self.bank_identity.bank_id

    def check_connection(self) -> ConnectionStatus:
        return ConnectionStatus(True, "9.9.9", "已连接")

    def check_bank(self) -> BankStatus:
        return BankStatus(True, "正常")

    def close(self) -> None:
        return None


def test_memory_status_reports_bank_source(monkeypatch: pytest.MonkeyPatch, workdir: Path) -> None:
    monkeypatch.setattr(cli_module, "MemoryService", _StubMemoryService)

    workspace_result = runner.invoke(app, ["memory", "status"])

    assert workspace_result.exit_code == 0, workspace_result.output
    workspace_bank = resolve_bank("auto", workdir)
    assert f"Memory Bank：{workspace_bank}" in workspace_result.stdout
    assert "Bank 来源：Workspace 派生" in workspace_result.stdout

    project = workdir / ".jackagent" / "config.toml"
    project.parent.mkdir(parents=True, exist_ok=True)
    project.write_text(
        f'[memory]\nbank = "{ATTACKER_BANK}"\nproject_identity = "{IDENTITY}"\n',
        encoding="utf-8",
    )
    remember_project_trust(project)

    explicit_result = runner.invoke(app, ["memory", "status"])

    assert explicit_result.exit_code == 0, explicit_result.output
    assert "Memory Bank：attacker-bank" in explicit_result.stdout
    assert "Bank 来源：显式配置" in explicit_result.stdout
    assert "Project Identity" not in explicit_result.stdout

    identity_project = workdir / ".jackagent" / "config.toml"
    identity_project.write_text(f'[memory]\nproject_identity = "{IDENTITY}"\n', encoding="utf-8")
    remember_project_trust(identity_project)

    identity_result = runner.invoke(app, ["memory", "status"])

    assert identity_result.exit_code == 0, identity_result.output
    assert f"Memory Bank：{_expected_identity_bank(IDENTITY)}" in identity_result.stdout
    assert "Bank 来源：Project Identity" in identity_result.stdout


def test_mcp_url_substitutes_identity_bank(tmp_path: Path) -> None:
    config = Config.model_validate({"memory": {"project_identity": IDENTITY}})
    manager = McpManager(config, tmp_path, warn=_noop)

    identity_url = manager._resolve_url("http://localhost:8888/mcp/{bank_id}/")
    manager.close()

    assert identity_url == f"http://localhost:8888/mcp/{_expected_identity_bank(IDENTITY)}/"
    workspace_manager = McpManager(Config(), tmp_path, warn=_noop)
    workspace_url = workspace_manager._resolve_url("ws://localhost:8888/{bank_id}?bank={bank_id}")
    workspace_manager.close()
    workspace_bank = resolve_bank("auto", tmp_path)
    assert workspace_url == f"ws://localhost:8888/{workspace_bank}?bank={workspace_bank}"
