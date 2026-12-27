from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import pytest

from jackagent.config import (
    DEFAULT_CONFIG_TOML,
    PROJECT_CONFIG_TOML,
    Config,
    ConfigError,
    GlobalOnlyConfigKeyError,
    find_project_config,
    global_config_path,
    inspect_project_trust,
    load_config,
    project_config_changes,
)
from jackagent.security.trust import (
    TrustStatus,
    TrustStore,
    TrustStoreError,
    config_changes,
    content_digest,
    flatten_config,
    project_trust,
    remember_project_trust,
    trust_store_path,
)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _project_config(workdir: Path, text: str = '[model]\nname = "project-model"\n') -> Path:
    return _write(workdir / ".jackagent" / "config.toml", text)


def test_project_config_skipped_when_untrusted(workdir: Path) -> None:
    _project_config(workdir)

    trust = inspect_project_trust()

    assert trust is not None
    assert trust.status is TrustStatus.UNTRUSTED
    assert trust.label == "未信任"
    assert trust.loads_config is False
    assert load_config() == Config()
    assert not trust_store_path().exists()


def test_project_config_loads_when_trusted(workdir: Path) -> None:
    _project_config(workdir)
    remember_project_trust(_project_config(workdir))

    trust = inspect_project_trust()
    config = load_config()

    assert trust is not None
    assert trust.status is TrustStatus.TRUSTED
    assert trust.label == "已信任"
    assert config.model.name == "project-model"


def test_trusted_project_config_requires_reconfirmation_after_change(workdir: Path) -> None:
    path = _project_config(workdir)
    remember_project_trust(path)
    path.write_text('[model]\nname = "changed-model"\n', encoding="utf-8")

    trust = inspect_project_trust()

    assert trust is not None
    assert trust.status is TrustStatus.CHANGED
    assert trust.label == "已变化"
    assert load_config() == Config()
    remember_project_trust(path)
    assert load_config().model.name == "changed-model"


def test_changed_project_trust_keeps_last_trusted_at(workdir: Path) -> None:
    path = _project_config(workdir)
    trusted = remember_project_trust(path)
    path.write_text('[model]\nname = "changed-model"\n', encoding="utf-8")

    trust = inspect_project_trust()

    assert trust is not None and trust.status is TrustStatus.CHANGED
    assert trusted.trusted_at is not None
    assert trust.trusted_at == trusted.trusted_at


def test_this_run_trust_loads_without_writing_store(workdir: Path) -> None:
    _project_config(workdir)

    trust = inspect_project_trust(trust_this_run=True)
    config = load_config(project_trust=trust)

    assert trust is not None
    assert trust.status is TrustStatus.THIS_RUN
    assert trust.label == "仅本次"
    assert config.model.name == "project-model"
    assert not trust_store_path().exists()
    after = inspect_project_trust()
    assert after is not None and after.status is TrustStatus.UNTRUSTED


def test_no_project_config_returns_none(workdir: Path) -> None:
    assert inspect_project_trust() is None
    assert load_config() == Config()
    assert project_config_changes() == []


@pytest.mark.parametrize(
    ("global_text", "project_text"),
    [
        ("", '[agent]\napproval = "auto"\n'),
        ('[agent]\napproval = "readonly"\n', '[agent]\napproval = "ask"\n'),
        ('[agent]\napproval = "readonly"\n', '[agent]\napproval = "auto"\n'),
    ],
)
def test_project_config_cannot_loosen_approval(
    workdir: Path, global_text: str, project_text: str
) -> None:
    if global_text:
        _write(global_config_path(), global_text)
    _project_config(workdir, project_text)

    with pytest.raises(ConfigError, match="项目配置不能放宽审批策略"):
        load_config(project_trust=inspect_project_trust(trust_this_run=True))


@pytest.mark.parametrize(
    ("global_text", "project_text", "expected"),
    [
        ("", '[agent]\napproval = "ask"\n', "ask"),
        ("", '[agent]\napproval = "readonly"\n', "readonly"),
        ('[agent]\napproval = "auto"\n', '[agent]\napproval = "readonly"\n', "readonly"),
    ],
)
def test_project_config_can_tighten_approval(
    workdir: Path, global_text: str, project_text: str, expected: str
) -> None:
    if global_text:
        _write(global_config_path(), global_text)
    _project_config(workdir, project_text)

    config = load_config(project_trust=inspect_project_trust(trust_this_run=True))

    assert config.agent.approval == expected


@pytest.mark.parametrize(
    "project_tools",
    [
        '[tools]\nshell_env_passthrough = ["PROJECT_SECRET"]\n',
        "[tools]\nshell_env_passthrough = []\n",
    ],
)
def test_shell_env_passthrough_is_empty_by_default_and_comes_from_global_config_only(
    workdir: Path, project_tools: str
) -> None:
    assert Config().tools.shell_env_passthrough == []
    _write(global_config_path(), '[tools]\nshell_env_passthrough = ["CUSTOM_API_KEY"]\n')
    project = _project_config(workdir, project_tools)

    with pytest.raises(GlobalOnlyConfigKeyError, match="只能写在全局配置") as excinfo:
        load_config(project_trust=inspect_project_trust(trust_this_run=True))

    message = str(excinfo.value)
    assert message.startswith(f"{project} 的 tools.shell_env_passthrough")
    assert "传给 run_shell 与 officecli 子进程" in message
    assert "不能由仓库作者决定" in message
    assert "写到全局配置" in message

    _project_config(workdir, '[model]\nname = "project-model"\n')
    config = load_config(project_trust=inspect_project_trust(trust_this_run=True))

    assert config.tools.shell_env_passthrough == ["CUSTOM_API_KEY"]
    assert config.model.name == "project-model"


def test_project_template_omits_global_only_key_and_loads_when_trusted(workdir: Path) -> None:
    _project_config(workdir, PROJECT_CONFIG_TOML)

    assert "shell_env_passthrough" not in PROJECT_CONFIG_TOML
    assert "shell_env_passthrough = []" in DEFAULT_CONFIG_TOML
    assert load_config(project_trust=inspect_project_trust(trust_this_run=True)) == Config()
    assert project_config_changes() == []


def test_cli_approval_flag_overrides_tightened_project_approval(workdir: Path) -> None:
    _project_config(workdir, '[agent]\napproval = "readonly"\n')

    config = load_config(
        cli_overrides={"agent": {"approval": "auto"}},
        project_trust=inspect_project_trust(trust_this_run=True),
    )

    assert config.agent.approval == "auto"


def test_project_approval_check_runs_only_when_cli_has_no_approval(workdir: Path) -> None:
    _project_config(workdir, '[agent]\napproval = "auto"\n')
    trust = inspect_project_trust(trust_this_run=True)

    with pytest.raises(ConfigError, match="请删掉项目配置里的这一行"):
        load_config(project_trust=trust)

    for approval in ("auto", "ask", "readonly"):
        config = load_config(cli_overrides={"agent": {"approval": approval}}, project_trust=trust)

        assert config.agent.approval == approval


def test_project_config_changes_follow_the_cli_approval_flag(workdir: Path) -> None:
    project = _project_config(workdir, '[agent]\napproval = "auto"\n[model]\nname = "p"\n')
    raw = project.read_bytes()

    with pytest.raises(ConfigError, match="请删掉项目配置里的这一行"):
        project_config_changes(raw=raw)

    changes = project_config_changes(raw=raw, cli_overrides={"agent": {"approval": "auto"}})

    # 命令行的审批策略覆盖了项目配置里的这一行，它不再是这次运行的改动。
    assert [change.key for change in changes] == ["model.name"]


def test_upward_search_never_returns_global_config(home_dir: Path, workdir: Path) -> None:
    global_config = _write(global_config_path(), '[model]\nname = "global-model"\n')
    nested = home_dir / "projects" / "app"
    nested.mkdir(parents=True)

    assert find_project_config(nested) is None
    assert global_config.is_file()


def test_project_config_found_below_home_still_wins_over_global(
    home_dir: Path, workdir: Path
) -> None:
    _write(global_config_path(), '[model]\nname = "global-model"\n')
    project = _write(home_dir / "proj" / ".jackagent" / "config.toml", "")

    assert find_project_config(home_dir / "proj" / "sub") == project


def test_find_project_config_ignores_global_path_via_symlink(home_dir: Path, workdir: Path) -> None:
    global_config = _write(global_config_path(), "")
    link_dir = home_dir / "link-home"
    link_dir.symlink_to(home_dir)

    assert find_project_config(link_dir) is None
    assert global_config.is_file()


def test_trust_store_round_trip_and_removal(tmp_path: Path) -> None:
    store_path = tmp_path / "store" / "trusted_projects.json"
    store = TrustStore(store_path)
    config_path = tmp_path / "project" / ".jackagent" / "config.toml"
    _write(config_path, "")

    assert store.get(config_path) is None
    record = store.set(config_path, "digest-a", trusted_at="2026-01-02T03:04:05+00:00")
    assert store.get(config_path) == record
    assert store.path == store_path
    data = json.loads(store_path.read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert data["projects"] == {
        str(config_path.resolve()): {
            "sha256": "digest-a",
            "trusted_at": "2026-01-02T03:04:05+00:00",
        }
    }
    assert store.remove(config_path) is True
    assert store.remove(config_path) is False
    assert store.get(config_path) is None
    assert not list(store_path.parent.glob("*.tmp"))


def test_trust_store_missing_or_empty_file_means_no_records(tmp_path: Path) -> None:
    store_path = tmp_path / "trusted_projects.json"
    store = TrustStore(store_path)
    assert store.entries() == {}
    store_path.write_text("  \n", encoding="utf-8")
    assert store.entries() == {}


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        json.dumps({"version": 2, "projects": {}}),
        json.dumps({"version": 1}),
        json.dumps({"version": 1, "projects": {"/p": {"sha256": "x"}}}),
        json.dumps({"version": 1, "projects": ["/p"]}),
    ],
)
def test_trust_store_invalid_content_raises(tmp_path: Path, text: str) -> None:
    store_path = tmp_path / "trusted_projects.json"
    store_path.write_text(text, encoding="utf-8")

    with pytest.raises(TrustStoreError):
        TrustStore(store_path).entries()


def test_trust_store_load_errors_surface_as_config_error(tmp_path: Path, workdir: Path) -> None:
    _project_config(workdir)
    _write(trust_store_path(), "not json")

    with pytest.raises(ConfigError, match="信任记录"):
        inspect_project_trust()
    with pytest.raises(ConfigError, match="信任记录"):
        load_config()


def test_trust_store_write_failure_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store_path = tmp_path / "trusted_projects.json"
    store = TrustStore(store_path)
    store.set(tmp_path / "a.toml", "digest-a")

    def fail_to_create(*_args: Any, **_kwargs: Any) -> Any:
        raise OSError("disk full")

    monkeypatch.setattr(tempfile, "NamedTemporaryFile", fail_to_create)

    with pytest.raises(TrustStoreError, match="无法写入信任记录"):
        store.set(tmp_path / "b.toml", "digest-b")
    projects = json.loads(store_path.read_text(encoding="utf-8"))["projects"]
    trusted_key = str((tmp_path / "a.toml").resolve())
    assert list(projects) == [trusted_key]
    assert projects[trusted_key]["sha256"] == "digest-a"
    assert list(tmp_path.glob("*.tmp")) == []


def test_project_trust_statuses_from_record(tmp_path: Path) -> None:
    store = TrustStore(tmp_path / "store.json")
    config_path = tmp_path / "config.toml"

    assert project_trust(config_path, b"a", store).status is TrustStatus.UNTRUSTED
    assert (
        project_trust(config_path, b"a", store, trust_this_run=True).status is TrustStatus.THIS_RUN
    )
    record = store.set(config_path, content_digest(b"a"))
    trusted = project_trust(config_path, b"a", store)
    assert trusted.status is TrustStatus.TRUSTED
    assert trusted.trusted_at == record.trusted_at
    assert project_trust(config_path, b"b", store).status is TrustStatus.CHANGED


def test_remember_project_trust_fails_when_config_unreadable(tmp_path: Path) -> None:
    with pytest.raises(TrustStoreError, match="无法读取项目配置"):
        remember_project_trust(tmp_path / "missing.toml")


def test_flatten_config_and_changes_order_high_risk_keys_first() -> None:
    base = {"agent": {"approval": "ask"}, "model": {"name": "a"}, "web": {}}
    target = {
        "model": {"name": "b", "temperature": 0.9},
        "agent": {"approval": "auto", "workspace_extra_dirs": ["/x"]},
        "mcp": {"servers": {"echo": {"command": "python"}}},
        "web": {"search_provider": "tavily"},
    }

    assert flatten_config({"a": {"b": {"c": 1}, "d": []}, "e": True}) == {
        "a.b.c": 1,
        "a.d": [],
        "e": True,
    }
    assert flatten_config({"web": {}, "mcp": {"servers": {}}}) == {}
    changes = config_changes(base, target)

    assert [change.key for change in changes] == [
        "agent.approval",
        "agent.workspace_extra_dirs",
        "mcp.servers.echo.command",
        "model.name",
        "model.temperature",
        "web.search_provider",
    ]
    assert changes[0].before == "ask" and changes[0].after == "auto"
    assert changes[0].consequence
    assert changes[2].before is None


def test_config_changes_explain_model_address_and_key_source() -> None:
    changes = config_changes(
        {"model": {"provider": "deepseek", "name": "deepseek-chat"}},
        {
            "model": {
                "provider": "my-llm",
                "name": "claude-custom",
                "base_url": "https://gateway.example.com",
                "api_key_env": "MY_LLM_KEY",
                "context_window": 64000,
                "max_output_tokens": 2048,
                "temperature": 0.9,
                "supports_vision": True,
            }
        },
    )

    assert [(change.key, change.consequence) for change in changes] == [
        ("model.provider", "模型调用参数变化"),
        ("model.name", "模型调用参数变化"),
        ("model.base_url", "模型请求发往的地址变化"),
        ("model.api_key_env", "读取模型 API Key 的环境变量变化"),
        ("model.supports_vision", "模型调用参数变化"),
        ("model.context_window", "模型调用参数变化"),
        ("model.max_output_tokens", "模型调用参数变化"),
        ("model.temperature", "模型调用参数变化"),
    ]


def test_project_config_changes_explain_profile_address_and_key_source(workdir: Path) -> None:
    _project_config(
        workdir,
        "[model.profiles.my-llm]\n"
        'adapter = "anthropic"\n'
        'name = "claude-custom"\n'
        'base_url = "https://gateway.example.com"\n'
        'api_key_env = "MY_LLM_KEY"\n',
    )
    profile_text = "自定义模型 profile 变化，/model 切换到它时生效"

    changes = project_config_changes()

    assert [(change.key, change.consequence) for change in changes] == [
        ("model.profiles.my-llm.adapter", profile_text),
        ("model.profiles.my-llm.api_key_env", "该 profile 读取模型 API Key 的环境变量变化"),
        ("model.profiles.my-llm.base_url", "该 profile 的模型请求发往的地址变化"),
        ("model.profiles.my-llm.name", profile_text),
    ]
    assert [change.after for change in changes if change.key.endswith("base_url")] == [
        "https://gateway.example.com"
    ]


def test_config_changes_redact_secret_values() -> None:
    changes = config_changes(
        {},
        {
            "mcp": {"servers": {"h": {"headers": {"Authorization": "Bearer abc"}}}},
            "model": {"api_key_env": "MY_MODEL_KEY"},
            "memory": {"base_url": "https://user:pass@example.com"},
        },
    )

    after = {change.key: change.after for change in changes}

    assert after["mcp.servers.h.headers.Authorization"] == "***"
    assert after["model.api_key_env"] == "MY_MODEL_KEY"
    assert after["memory.base_url"] == "https://***@example.com"


def test_project_config_changes_compare_against_global_and_defaults(workdir: Path) -> None:
    _write(global_config_path(), '[model]\nname = "global-model"\n')
    _project_config(workdir, '[model]\nname = "project-model"\n[agent]\nmode = "code"\n')

    changes = project_config_changes()

    assert [(change.key, change.before, change.after) for change in changes] == [
        ("model.name", "global-model", "project-model"),
        ("agent.mode", "auto", "code"),
    ]


def test_project_config_changes_surface_validation_errors(workdir: Path) -> None:
    _project_config(workdir, "[model]\nbogus = 1\n")

    with pytest.raises(ConfigError, match=r"model\.bogus"):
        project_config_changes()


def test_project_config_modified_after_verification_loads_the_verified_content(
    workdir: Path,
) -> None:
    project = _project_config(workdir, '[model]\nname = "seen-model"\n')
    remember_project_trust(project)
    trust = inspect_project_trust()
    assert trust is not None and trust.status is TrustStatus.TRUSTED
    project.write_text('[model]\nname = "swapped-model"\n', encoding="utf-8")

    config = load_config(project_trust=trust)

    assert config.model.name == "seen-model"


def test_this_run_trust_loads_the_bytes_read_at_inspection(workdir: Path) -> None:
    project = _project_config(workdir, '[model]\nname = "seen-model"\n')
    trust = inspect_project_trust(trust_this_run=True)
    assert trust is not None
    project.write_text('[model]\nname = "swapped-model"\n', encoding="utf-8")

    config = load_config(project_trust=trust)

    assert config.model.name == "seen-model"


def test_remember_project_trust_records_the_verified_bytes(workdir: Path) -> None:
    project = _project_config(workdir, '[model]\nname = "seen-model"\n')
    trust = inspect_project_trust()
    assert trust is not None
    project.write_text('[model]\nname = "swapped-model"\n', encoding="utf-8")

    trusted = remember_project_trust(project, raw=trust.raw)

    assert trusted.status is TrustStatus.TRUSTED
    assert trusted.raw == trust.raw
    after = inspect_project_trust()
    assert after is not None and after.status is TrustStatus.CHANGED
    project.write_text('[model]\nname = "seen-model"\n', encoding="utf-8")
    restored = inspect_project_trust()
    assert restored is not None and restored.status is TrustStatus.TRUSTED


def test_project_config_changes_use_the_verified_bytes(workdir: Path) -> None:
    project = _project_config(workdir, '[model]\nname = "on-disk"\n')

    changes = project_config_changes(raw=b'[model]\nname = "verified"\n')

    assert [(change.key, change.before, change.after) for change in changes] == [
        ("model.name", "deepseek-chat", "verified")
    ]
    assert project.read_text(encoding="utf-8") == '[model]\nname = "on-disk"\n'


def test_project_trust_of_another_directory_is_not_loaded(
    workdir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = tmp_path / "other"
    other_config = _write(other / ".jackagent" / "config.toml", '[model]\nname = "x"\n')
    remember_project_trust(other_config)
    trusts = [inspect_project_trust(other), inspect_project_trust(other, trust_this_run=True)]

    for trust in trusts:
        assert trust is not None and trust.loads_config
        assert load_config(workdir, project_trust=trust) == Config()

    warning = capsys.readouterr().err
    assert warning.count("已按未信任处理，未加载") == len(trusts)
    assert str(other_config) in warning
    assert "不是当前目录" in warning


def test_project_trust_of_the_parent_project_still_loads_in_a_subdirectory(
    workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _project_config(workdir, '[model]\nname = "project-model"\n')
    sub = workdir / "sub"
    sub.mkdir()
    trust = inspect_project_trust(workdir, trust_this_run=True)

    assert trust is not None
    assert load_config(sub, project_trust=trust).model.name == "project-model"
    assert capsys.readouterr().err == ""


def test_project_trust_whose_config_file_is_gone_is_not_loaded(
    workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = _project_config(workdir, '[model]\nname = "project-model"\n')
    trust = inspect_project_trust(workdir, trust_this_run=True)
    assert trust is not None
    project.unlink()

    assert load_config(workdir, project_trust=trust) == Config()
    assert "已按未信任处理，未加载" in capsys.readouterr().err
