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
    ModelConfig,
    ModelProfile,
    find_project_config,
    global_config_path,
    inspect_project_trust,
    list_model_options,
    load_config,
    model_config_for_provider,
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
    assert "export JACKAGENT_API_KEY=" in str(excinfo.value)


def test_present_api_key_returned(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    assert require_model_api_key(Config()) == "dummy"


def test_custom_api_key_env_honored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MY_KEY", "value")
    config = Config.model_validate({"model": {"api_key_env": "MY_KEY"}})
    assert require_model_api_key(config) == "value"


def test_empty_api_key_env_means_no_key_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JACKAGENT_API_KEY", raising=False)
    config = Config.model_validate({"model": {"api_key_env": ""}})
    assert require_model_api_key(config) == ""


def test_provider_preset_applies_defaults(home_dir: Path, workdir: Path) -> None:
    _write(global_config_path(), '[model]\nprovider = "anthropic"\n')
    config = load_config()
    assert config.model.name == "claude-sonnet-4-5"
    assert config.model.base_url == ""
    assert config.model.api_key_env == "JACKAGENT_API_KEY"
    assert config.model.context_window == 200000
    assert config.model.supports_vision is True
    assert config.model.adapter == "anthropic"


def test_provider_preset_explicit_fields_override_defaults(home_dir: Path, workdir: Path) -> None:
    _write(
        global_config_path(),
        '[model]\nprovider = "openai"\nname = "gpt-custom"\ncontext_window = 32000\n',
    )
    config = load_config()
    assert config.model.name == "gpt-custom"
    assert config.model.context_window == 32000
    assert config.model.base_url == "https://api.openai.com/v1"
    assert config.model.api_key_env == "JACKAGENT_API_KEY"


def test_provider_preset_defaults_merge_across_layers(home_dir: Path, workdir: Path) -> None:
    _write(global_config_path(), '[model]\nprovider = "openai"\n')
    _write(workdir / ".jackagent" / "config.toml", '[model]\nname = "project-model"\n')
    _trust_project()
    config = load_config()
    assert config.model.provider == "openai"
    assert config.model.name == "project-model"
    assert config.model.base_url == "https://api.openai.com/v1"
    assert config.model.api_key_env == "JACKAGENT_API_KEY"


def test_custom_model_profile_resolves_defaults(home_dir: Path, workdir: Path) -> None:
    _write(
        workdir / ".jackagent" / "config.toml",
        '[model]\nprovider = "my-llm"\n\n'
        "[model.profiles.my-llm]\n"
        'adapter = "anthropic"\n'
        'name = "claude-custom"\n'
        'base_url = "https://gateway.example.com"\n'
        'api_key_env = "MY_LLM_KEY"\n'
        "context_window = 64000\n"
        "supports_vision = true\n"
        "max_output_tokens = 2048\n",
    )
    _trust_project()
    config = load_config()
    assert config.model.provider == "my-llm"
    assert config.model.adapter == "anthropic"
    assert config.model.name == "claude-custom"
    assert config.model.base_url == "https://gateway.example.com"
    assert config.model.api_key_env == "MY_LLM_KEY"
    assert config.model.context_window == 64000
    assert config.model.supports_vision is True
    assert config.model.max_output_tokens == 2048


def test_custom_profile_defined_in_global_can_be_selected_in_project(
    home_dir: Path, workdir: Path
) -> None:
    _write(
        global_config_path(),
        "[model.profiles.my-llm]\n"
        'adapter = "openai"\n'
        'name = "my-model"\n'
        'base_url = "http://localhost:8000/v1"\n',
    )
    _write(workdir / ".jackagent" / "config.toml", '[model]\nprovider = "my-llm"\n')
    _trust_project()
    config = load_config()
    assert config.model.provider == "my-llm"
    assert config.model.name == "my-model"
    assert config.model.base_url == "http://localhost:8000/v1"
    assert config.model.api_key_env == ""
    assert config.model.adapter == "openai"


def test_unknown_provider_rejected(home_dir: Path, workdir: Path) -> None:
    _write(workdir / ".jackagent" / "config.toml", '[model]\nprovider = "bogus"\n')
    _trust_project()
    with pytest.raises(ConfigError, match="不支持的模型 provider"):
        load_config()


def test_openai_compatible_requires_base_url_and_name(home_dir: Path, workdir: Path) -> None:
    _write(workdir / ".jackagent" / "config.toml", '[model]\nprovider = "openai_compatible"\n')
    with pytest.raises(ConfigError, match=r"model\.name 不能为空"):
        load_config(project_trust=_trust_this_run())
    _write(
        workdir / ".jackagent" / "config.toml",
        '[model]\nprovider = "openai_compatible"\nname = "my-model"\n',
    )
    with pytest.raises(ConfigError, match=r"model\.base_url"):
        load_config(project_trust=_trust_this_run())


def test_profile_name_cannot_shadow_builtin_provider(home_dir: Path, workdir: Path) -> None:
    _write(
        workdir / ".jackagent" / "config.toml",
        '[model.profiles.openai]\nname = "shadow"\n',
    )
    _trust_project()
    with pytest.raises(ConfigError, match="与内置 provider 冲突"):
        load_config()


def test_model_config_for_provider_uses_preset_defaults_and_keeps_overrides() -> None:
    base = ModelConfig(
        provider="deepseek",
        temperature=0.7,
        max_output_tokens=2048,
        base_url="https://proxy.example.com",
    )

    openai = model_config_for_provider(base, "openai")
    assert openai.provider == "openai"
    assert openai.name == "gpt-4o-mini"
    assert openai.base_url == "https://api.openai.com/v1"
    assert openai.api_key_env == "JACKAGENT_API_KEY"
    assert openai.context_window == 128000
    assert openai.temperature == 0.7
    assert openai.max_output_tokens == 2048

    same = model_config_for_provider(base, "deepseek")
    assert same == base
    renamed = model_config_for_provider(base, "deepseek", name="deepseek-reasoner")
    assert renamed.name == "deepseek-reasoner"
    assert renamed.base_url == "https://proxy.example.com"


def test_list_model_options_include_presets_profiles_and_current() -> None:
    config = ModelConfig(
        provider="deepseek",
        profiles={
            "my-llm": ModelProfile(
                adapter="openai",
                name="my-model",
                base_url="http://localhost:8000/v1",
            )
        },
    )

    options = list_model_options(config, config)

    keys = [option.key for option in options]
    assert "deepseek" in keys
    assert "openai" in keys
    assert "my-llm" in keys
    assert "openai_compatible" not in keys
    my_llm = next(option for option in options if option.key == "my-llm")
    assert my_llm.model_config.name == "my-model"
    assert my_llm.source == "profile"
    assert my_llm.source_label == "自定义 profile"


def test_list_model_options_use_current_config_for_current_provider() -> None:
    base = ModelConfig(provider="deepseek")
    current = ModelConfig(provider="openai", name="gpt-4o")

    options = list_model_options(base, current)

    openai = next(option for option in options if option.key == "openai")
    assert openai.model_config == current
    deepseek = next(option for option in options if option.key == "deepseek")
    assert deepseek.model_config.name == "deepseek-chat"

    compatible = ModelConfig(
        provider="openai_compatible",
        name="local-model",
        base_url="http://localhost:9000/v1",
    )
    compatible_options = list_model_options(base, compatible)
    assert any(
        option.key == "openai_compatible" and option.source == "current"
        for option in compatible_options
    )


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
