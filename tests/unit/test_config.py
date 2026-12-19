from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from jackagent.config import (
    DEFAULT_CONFIG_TOML,
    Config,
    ConfigError,
    MissingApiKeyError,
    find_project_config,
    global_config_path,
    load_config,
    require_model_api_key,
)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_defaults_without_config_files(workdir: Path) -> None:
    assert load_config() == Config()
    assert global_config_path() == Path.home() / ".jackagent" / "config.toml"


def test_default_config_template_matches_defaults() -> None:
    parsed = tomllib.loads(DEFAULT_CONFIG_TOML)
    assert Config.model_validate(parsed) == Config()


def test_global_config_overrides_defaults(home_dir: Path, workdir: Path) -> None:
    _write(global_config_path(), '[model]\nname = "global-model"\n')
    config = load_config()
    assert config.model.name == "global-model"
    assert config.model.base_url == "https://api.deepseek.com"


def test_project_config_overrides_global(home_dir: Path, workdir: Path) -> None:
    _write(global_config_path(), '[model]\nname = "global-model"\ntemperature = 0.5\n')
    _write(workdir / ".jackagent" / "config.toml", '[model]\nname = "project-model"\n')
    config = load_config()
    assert config.model.name == "project-model"
    assert config.model.temperature == 0.5


def test_cli_overrides_take_highest_precedence(home_dir: Path, workdir: Path) -> None:
    _write(global_config_path(), '[model]\nname = "global-model"\n')
    _write(workdir / ".jackagent" / "config.toml", '[model]\nname = "project-model"\n')
    config = load_config(cli_overrides={"model": {"name": "cli-model"}})
    assert config.model.name == "cli-model"


def test_lists_replace_instead_of_merge(home_dir: Path, workdir: Path) -> None:
    _write(
        global_config_path(),
        '[tools]\nenabled = ["fs", "shell"]\n[agent]\nworkspace_extra_dirs = ["/global"]\n',
    )
    _write(
        workdir / ".jackagent" / "config.toml",
        '[tools]\nenabled = ["todo"]\n[agent]\nworkspace_extra_dirs = ["/project"]\n',
    )
    config = load_config()
    assert config.tools.enabled == ["todo"]
    assert config.agent.workspace_extra_dirs == ["/project"]


def test_project_config_discovered_from_nested_cwd(workdir: Path) -> None:
    project_config = _write(workdir / ".jackagent" / "config.toml", '[ui]\ntheme = "light"\n')
    nested = workdir / "a" / "b"
    nested.mkdir(parents=True)
    assert find_project_config(nested) == project_config
    assert load_config(cwd=nested).ui.theme == "light"


def test_unknown_key_reports_path_and_key(home_dir: Path, workdir: Path) -> None:
    project = _write(workdir / ".jackagent" / "config.toml", "[model]\nunknown_field = 1\n")
    with pytest.raises(ConfigError) as excinfo:
        load_config()
    message = str(excinfo.value)
    assert str(project) in message
    assert "model.unknown_field" in message
    assert "未知配置键" in message


def test_unknown_top_level_key_reports_key(home_dir: Path, workdir: Path) -> None:
    _write(workdir / ".jackagent" / "config.toml", "[mcp]\nfoo = 1\n")
    with pytest.raises(ConfigError, match="mcp"):
        load_config()


def test_type_error_reports_path_and_key(home_dir: Path, workdir: Path) -> None:
    project = _write(workdir / ".jackagent" / "config.toml", '[tools]\nshell_timeout_s = "abc"\n')
    with pytest.raises(ConfigError) as excinfo:
        load_config()
    message = str(excinfo.value)
    assert str(project) in message
    assert "tools.shell_timeout_s" in message


def test_non_positive_int_rejected(home_dir: Path, workdir: Path) -> None:
    _write(workdir / ".jackagent" / "config.toml", "[tools]\nshell_timeout_s = 0\n")
    with pytest.raises(ConfigError, match=r"tools\.shell_timeout_s"):
        load_config()


def test_invalid_toml_reports_path(home_dir: Path, workdir: Path) -> None:
    project = _write(workdir / ".jackagent" / "config.toml", "[model\nname =")
    with pytest.raises(ConfigError) as excinfo:
        load_config()
    message = str(excinfo.value)
    assert str(project) in message
    assert "TOML" in message


def test_invalid_cli_override_reports_source(home_dir: Path, workdir: Path) -> None:
    with pytest.raises(ConfigError) as excinfo:
        load_config(cli_overrides={"model": {"name": 1}})
    message = str(excinfo.value)
    assert "命令行参数" in message
    assert "model.name" in message


def test_missing_api_key_raises_with_export_hint() -> None:
    with pytest.raises(MissingApiKeyError) as excinfo:
        require_model_api_key(Config())
    assert "export DEEPSEEK_API_KEY=" in str(excinfo.value)


def test_present_api_key_returned(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "dummy")
    assert require_model_api_key(Config()) == "dummy"


def test_custom_api_key_env_honored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MY_KEY", "value")
    config = Config.model_validate({"model": {"api_key_env": "MY_KEY"}})
    assert require_model_api_key(config) == "value"
