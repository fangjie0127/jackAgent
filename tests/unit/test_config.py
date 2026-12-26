from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from jackagent.config import (
    DEFAULT_CONFIG_TOML,
    DEFAULT_ENABLED_TOOLS,
    Config,
    ConfigError,
    MissingApiKeyError,
    find_project_config,
    global_config_path,
    inspect_project_trust,
    load_config,
    require_model_api_key,
)
from jackagent.security.trust import ProjectTrust, TrustStatus, remember_project_trust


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


def test_lists_replace_instead_of_merge(home_dir: Path, workdir: Path) -> None:
    _write(
        global_config_path(),
        '[tools]\nenabled = ["fs", "shell"]\n[agent]\nworkspace_extra_dirs = ["/global"]\n',
    )
    _write(
        workdir / ".jackagent" / "config.toml",
        '[tools]\nenabled = ["todo"]\n[agent]\nworkspace_extra_dirs = ["/project"]\n',
    )
    _trust_project()
    config = load_config()
    assert config.tools.enabled == ["todo"]
    assert config.agent.workspace_extra_dirs == ["/project"]


def test_project_config_discovered_from_nested_cwd(workdir: Path) -> None:
    project_config = _write(workdir / ".jackagent" / "config.toml", '[agent]\nmode = "code"\n')
    nested = workdir / "a" / "b"
    nested.mkdir(parents=True)
    assert find_project_config(nested) == project_config
    assert load_config(cwd=nested).agent.mode == "auto"
    _trust_project()
    assert load_config(cwd=nested).agent.mode == "code"


@pytest.mark.parametrize(
    "text",
    [
        "[agent]\nmax_turns = 10\n",
        "[tools]\nread_file_max_lines = 100\n",
        '[observability]\notlp_endpoint = "http://localhost:4318"\n',
        '[ui]\ntheme = "light"\n',
    ],
)
def test_removed_config_keys_rejected(home_dir: Path, workdir: Path, text: str) -> None:
    _write(workdir / ".jackagent" / "config.toml", text)
    with pytest.raises(ConfigError, match="未知配置键"):
        load_config(project_trust=_trust_this_run())


def test_unknown_key_reports_path_and_key(home_dir: Path, workdir: Path) -> None:
    project = _write(workdir / ".jackagent" / "config.toml", "[model]\nunknown_field = 1\n")
    _trust_project()
    with pytest.raises(ConfigError) as excinfo:
        load_config()
    message = str(excinfo.value)
    assert str(project) in message
    assert "model.unknown_field" in message
    assert "未知配置键" in message


def test_unknown_top_level_key_reports_key(home_dir: Path, workdir: Path) -> None:
    _write(workdir / ".jackagent" / "config.toml", "[mcp]\nfoo = 1\n")
    _trust_project()
    with pytest.raises(ConfigError, match="mcp"):
        load_config()


def test_type_error_reports_path_and_key(home_dir: Path, workdir: Path) -> None:
    project = _write(workdir / ".jackagent" / "config.toml", '[tools]\nshell_timeout_s = "abc"\n')
    _trust_project()
    with pytest.raises(ConfigError) as excinfo:
        load_config()
    message = str(excinfo.value)
    assert str(project) in message
    assert "tools.shell_timeout_s" in message


def test_non_positive_int_rejected(home_dir: Path, workdir: Path) -> None:
    _write(workdir / ".jackagent" / "config.toml", "[tools]\nshell_timeout_s = 0\n")
    _trust_project()
    with pytest.raises(ConfigError, match=r"tools\.shell_timeout_s"):
        load_config()


def test_invalid_toml_reports_path(home_dir: Path, workdir: Path) -> None:
    project = _write(workdir / ".jackagent" / "config.toml", "[model\nname =")
    _trust_project()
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


def test_mcp_stdio_and_http_servers_load(workdir: Path) -> None:
    _write(
        workdir / ".jackagent" / "config.toml",
        "[mcp.servers.echo]\n"
        'command = "python"\n'
        'args = ["-m", "echo_server"]\n'
        'cwd = "."\n'
        'risk = "exec"\n'
        "timeout_s = 12\n"
        "[mcp.servers.echo.env]\n"
        'GREETING = "你好"\n'
        "[mcp.servers.echo.tool_risks]\n"
        'echo = "readonly"\n'
        "[mcp.servers.hindsight]\n"
        'transport = "streamable_http"\n'
        'url = "http://localhost:8888/mcp/{bank_id}/"\n'
        "[mcp.servers.hindsight.headers]\n"
        'Authorization = "Bearer ${HINDSIGHT_API_KEY}"\n',
    )
    _trust_project()
    config = load_config()
    echo = config.mcp.servers["echo"]
    assert echo.enabled is True
    assert echo.transport == "stdio"
    assert echo.command == "python"
    assert echo.args == ["-m", "echo_server"]
    assert echo.env == {"GREETING": "你好"}
    assert echo.cwd == "."
    assert echo.timeout_s == 12.0
    assert echo.risk == "exec"
    assert echo.tool_risks == {"echo": "readonly"}
    hindsight = config.mcp.servers["hindsight"]
    assert hindsight.transport == "streamable_http"
    assert hindsight.url == "http://localhost:8888/mcp/{bank_id}/"
    assert hindsight.headers == {"Authorization": "Bearer ${HINDSIGHT_API_KEY}"}
    assert hindsight.risk == "write"


def test_mcp_stdio_requires_command(home_dir: Path, workdir: Path) -> None:
    _write(workdir / ".jackagent" / "config.toml", '[mcp.servers.echo]\ntransport = "stdio"\n')
    _trust_project()
    with pytest.raises(ConfigError, match="stdio transport 必须配置 command"):
        load_config()


def test_mcp_http_requires_url(home_dir: Path, workdir: Path) -> None:
    _write(
        workdir / ".jackagent" / "config.toml",
        '[mcp.servers.web]\ntransport = "streamable_http"\n',
    )
    _trust_project()
    with pytest.raises(ConfigError, match="streamable_http transport 必须配置 url"):
        load_config()


def test_mcp_invalid_server_name_rejected(home_dir: Path, workdir: Path) -> None:
    _write(
        workdir / ".jackagent" / "config.toml",
        '[mcp.servers."bad name"]\ncommand = "python"\n',
    )
    _trust_project()
    with pytest.raises(ConfigError, match="server 名称"):
        load_config()


def test_mcp_invalid_risk_rejected(home_dir: Path, workdir: Path) -> None:
    _write(
        workdir / ".jackagent" / "config.toml",
        '[mcp.servers.echo]\ncommand = "python"\nrisk = "dangerous"\n',
    )
    _trust_project()
    with pytest.raises(ConfigError, match=r"mcp\.servers\.echo\.risk"):
        load_config()


def test_mcp_group_enabled_by_default() -> None:
    assert "mcp" in DEFAULT_ENABLED_TOOLS
    assert "mcp" in Config().tools.enabled


def test_subagent_group_enabled_by_default() -> None:
    assert "subagent" in DEFAULT_ENABLED_TOOLS
    assert "subagent" in Config().tools.enabled


def test_web_group_enabled_by_default_without_backend() -> None:
    assert "web" in DEFAULT_ENABLED_TOOLS
    assert "web" in Config().tools.enabled
    config = Config()
    assert config.web.search_provider == "none"
    assert config.web.max_results == 5
    assert config.web.max_content_chars == 30000


def test_web_searxng_requires_base_url(home_dir: Path, workdir: Path) -> None:
    _write(workdir / ".jackagent" / "config.toml", '[web]\nsearch_provider = "searxng"\n')
    _trust_project()
    with pytest.raises(ConfigError, match="base_url"):
        load_config()


def test_web_invalid_provider_rejected(home_dir: Path, workdir: Path) -> None:
    _write(workdir / ".jackagent" / "config.toml", '[web]\nsearch_provider = "bing"\n')
    _trust_project()
    with pytest.raises(ConfigError, match=r"web\.search_provider"):
        load_config()


def test_web_backend_config_loads(home_dir: Path, workdir: Path) -> None:
    _write(
        workdir / ".jackagent" / "config.toml",
        '[web]\nsearch_provider = "searxng"\nbase_url = "http://localhost:8888"\n'
        "timeout_s = 10\nmax_results = 3\nmax_content_chars = 1000\n",
    )
    _trust_project()
    config = load_config()
    assert config.web.search_provider == "searxng"
    assert config.web.base_url == "http://localhost:8888"
    assert config.web.timeout_s == 10
    assert config.web.max_results == 3
    assert config.web.max_content_chars == 1000


def test_default_config_template_has_hindsight_mcp_example() -> None:
    assert "[mcp.servers.hindsight]" in DEFAULT_CONFIG_TOML
    assert 'url = "http://localhost:8888/mcp/{bank_id}/"' in DEFAULT_CONFIG_TOML
    assert 'Authorization = "Bearer ${HINDSIGHT_API_KEY}"' in DEFAULT_CONFIG_TOML
    example = Config.model_validate(
        {
            "mcp": {
                "servers": {
                    "hindsight": {
                        "transport": "streamable_http",
                        "url": "http://localhost:8888/mcp/{bank_id}/",
                        "headers": {"Authorization": "Bearer ${HINDSIGHT_API_KEY}"},
                        "risk": "write",
                        "tool_risks": {"recall": "readonly", "reflect": "readonly"},
                    }
                }
            }
        }
    )
    assert example.mcp.servers["hindsight"].tool_risks["recall"] == "readonly"
