from __future__ import annotations

import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

GLOBAL_CONFIG_DIR = ".jackagent"
PROJECT_CONFIG_DIR = ".jackagent"
CONFIG_FILE_NAME = "config.toml"
CLI_OVERRIDE_SOURCE = "命令行参数"

ToolName = Literal[
    "fs", "shell", "office", "todo", "ask_user", "image", "memory", "mcp", "subagent", "web"
]
DEFAULT_ENABLED_TOOLS: tuple[ToolName, ...] = (
    "fs",
    "shell",
    "office",
    "todo",
    "ask_user",
    "image",
    "memory",
    "mcp",
    "subagent",
    "web",
)
McpRisk = Literal["readonly", "write", "exec", "network"]
WebSearchProvider = Literal["none", "tavily", "searxng"]
ModelAdapter = Literal["openai", "anthropic", "gemini", "litellm"]
ModelOptionSource = Literal["preset", "profile", "current"]
MODEL_OPTION_SOURCE_LABELS: dict[ModelOptionSource, str] = {
    "preset": "内置预设",
    "profile": "自定义 profile",
    "current": "当前配置",
}
MCP_SERVER_NAME_PATTERN = re.compile(r"[A-Za-z0-9_-]+")
MODEL_PROFILE_NAME_PATTERN = MCP_SERVER_NAME_PATTERN
DEFAULT_MODEL_API_KEY_ENV = "JACKAGENT_API_KEY"


@dataclass(frozen=True)
class ModelPreset:
    adapter: ModelAdapter
    name: str
    base_url: str
    api_key_env: str
    context_window: int
    supports_vision: bool
    max_output_tokens: int = 8192


BUILTIN_MODEL_PRESETS: dict[str, ModelPreset] = {
    "deepseek": ModelPreset(
        adapter="openai",
        name="deepseek-chat",
        base_url="https://api.deepseek.com",
        api_key_env=DEFAULT_MODEL_API_KEY_ENV,
        context_window=131072,
        supports_vision=False,
    ),
    "openai": ModelPreset(
        adapter="openai",
        name="gpt-4o-mini",
        base_url="https://api.openai.com/v1",
        api_key_env=DEFAULT_MODEL_API_KEY_ENV,
        context_window=128000,
        supports_vision=True,
    ),
    "anthropic": ModelPreset(
        adapter="anthropic",
        name="claude-sonnet-4-5",
        base_url="",
        api_key_env=DEFAULT_MODEL_API_KEY_ENV,
        context_window=200000,
        supports_vision=True,
    ),
    "gemini": ModelPreset(
        adapter="gemini",
        name="gemini-2.5-flash",
        base_url="",
        api_key_env=DEFAULT_MODEL_API_KEY_ENV,
        context_window=1048576,
        supports_vision=True,
    ),
    "qwen": ModelPreset(
        adapter="openai",
        name="qwen-plus",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        api_key_env=DEFAULT_MODEL_API_KEY_ENV,
        context_window=131072,
        supports_vision=False,
    ),
    "openrouter": ModelPreset(
        adapter="openai",
        name="deepseek/deepseek-chat",
        base_url="https://openrouter.ai/api/v1",
        api_key_env=DEFAULT_MODEL_API_KEY_ENV,
        context_window=131072,
        supports_vision=False,
    ),
    "ollama": ModelPreset(
        adapter="openai",
        name="llama3.1",
        base_url="http://localhost:11434/v1",
        api_key_env="",
        context_window=8192,
        supports_vision=False,
    ),
    "openai_compatible": ModelPreset(
        adapter="openai",
        name="",
        base_url="",
        api_key_env="",
        context_window=131072,
        supports_vision=False,
    ),
    "litellm": ModelPreset(
        adapter="litellm",
        name="deepseek/deepseek-chat",
        base_url="",
        api_key_env="",
        context_window=131072,
        supports_vision=False,
    ),
}


class ConfigError(Exception):
    pass


class MissingApiKeyError(ConfigError):
    def __init__(self, env_var: str) -> None:
        self.env_var = env_var
        super().__init__(f"未设置模型 API Key 环境变量 {env_var}，请先执行：export {env_var}=...")


class ModelProfile(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    adapter: ModelAdapter = "openai"
    name: str = ""
    base_url: str = ""
    api_key_env: str = ""
    context_window: int | None = Field(default=None, gt=0)
    supports_vision: bool | None = None
    max_output_tokens: int | None = Field(default=None, gt=0)


class ModelConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    provider: str = "deepseek"
    name: str = "deepseek-chat"
    base_url: str = "https://api.deepseek.com"
    api_key_env: str = DEFAULT_MODEL_API_KEY_ENV
    context_window: int = Field(default=131072, gt=0)
    supports_vision: bool = False
    temperature: float = Field(default=0.2, ge=0, le=2)
    max_output_tokens: int = Field(default=8192, gt=0)
    profiles: dict[str, ModelProfile] = Field(default_factory=dict)

    @field_validator("profiles")
    @classmethod
    def _validate_profile_names(cls, value: dict[str, ModelProfile]) -> dict[str, ModelProfile]:
        for name in value:
            if MODEL_PROFILE_NAME_PATTERN.fullmatch(name) is None:
                raise ValueError(f"profile 名称 '{name}' 无效，只能包含字母、数字、下划线和连字符")
            if name in BUILTIN_MODEL_PRESETS:
                raise ValueError(f"profile 名称 '{name}' 与内置 provider 冲突")
        return value

    @model_validator(mode="after")
    def _resolve_provider_defaults(self, info: ValidationInfo) -> ModelConfig:
        defaults = _provider_defaults(self)
        if defaults is None:
            if _is_layer_validation(info):
                return self
            supported = "、".join(BUILTIN_MODEL_PRESETS)
            raise ValueError(
                f"不支持的模型 provider：{self.provider}"
                f"（可选：{supported} 或已定义的 model.profiles.<name>）"
            )
        for field, value in defaults.items():
            if field not in self.model_fields_set:
                object.__setattr__(self, field, value)
        if not self.name.strip():
            raise ValueError("model.name 不能为空")
        if self.provider == "openai_compatible" and not self.base_url.strip():
            raise ValueError("provider = openai_compatible 时必须配置 model.base_url")
        return self

    @property
    def adapter(self) -> ModelAdapter:
        preset = BUILTIN_MODEL_PRESETS.get(self.provider)
        if preset is not None:
            return preset.adapter
        profile = self.profiles.get(self.provider)
        if profile is not None:
            return profile.adapter
        raise ConfigError(f"不支持的模型 provider：{self.provider}")


def _provider_defaults(model: ModelConfig) -> dict[str, Any] | None:
    preset = BUILTIN_MODEL_PRESETS.get(model.provider)
    if preset is not None:
        return {
            "name": preset.name,
            "base_url": preset.base_url,
            "api_key_env": preset.api_key_env,
            "context_window": preset.context_window,
            "supports_vision": preset.supports_vision,
            "max_output_tokens": preset.max_output_tokens,
        }
    profile = model.profiles.get(model.provider)
    if profile is None:
        return None
    return {
        "name": profile.name,
        "base_url": profile.base_url,
        "api_key_env": profile.api_key_env,
        "context_window": 131072 if profile.context_window is None else profile.context_window,
        "supports_vision": False if profile.supports_vision is None else profile.supports_vision,
        "max_output_tokens": (
            8192 if profile.max_output_tokens is None else profile.max_output_tokens
        ),
    }


@dataclass(frozen=True)
class ModelOption:
    key: str
    model_config: ModelConfig
    source: ModelOptionSource

    @property
    def source_label(self) -> str:
        return MODEL_OPTION_SOURCE_LABELS[self.source]


def model_config_with_name(model_config: ModelConfig, name: str) -> ModelConfig:
    if name == model_config.name:
        return model_config
    return model_config.model_copy(update={"name": name})


def model_config_for_provider(
    base: ModelConfig,
    provider: str,
    *,
    name: str | None = None,
) -> ModelConfig:
    if provider == base.provider:
        return base if name is None else model_config_with_name(base, name)
    data: dict[str, Any] = {
        "provider": provider,
        "temperature": base.temperature,
        "profiles": base.profiles,
    }
    if "max_output_tokens" in base.model_fields_set:
        data["max_output_tokens"] = base.max_output_tokens
    if name is not None:
        data["name"] = name
    try:
        return ModelConfig(**data)
    except ValidationError as exc:
        raise ConfigError(_format_validation_error(f"模型 provider {provider}", exc)) from exc


def list_model_options(base: ModelConfig, current: ModelConfig) -> list[ModelOption]:
    options: list[ModelOption] = []
    for key in BUILTIN_MODEL_PRESETS:
        if key == "openai_compatible":
            continue
        config = current if key == current.provider else _option_config(base, key)
        if config is None:
            continue
        options.append(ModelOption(key=key, model_config=config, source="preset"))
    for key in base.profiles:
        config = current if key == current.provider else _option_config(base, key)
        if config is None:
            continue
        options.append(ModelOption(key=key, model_config=config, source="profile"))
    if not any(option.key == current.provider for option in options):
        options.append(ModelOption(key=current.provider, model_config=current, source="current"))
    return options


def _option_config(base: ModelConfig, provider: str) -> ModelConfig | None:
    try:
        return model_config_for_provider(base, provider)
    except ConfigError:
        return None


def _is_layer_validation(info: ValidationInfo) -> bool:
    context = info.context
    return isinstance(context, Mapping) and bool(context.get("layer"))


class AgentConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    approval: Literal["auto", "ask", "readonly"] = "ask"
    mode: Literal["auto", "code", "office"] = "auto"
    workspace_extra_dirs: list[str] = Field(default_factory=list)


class ToolsConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    enabled: list[ToolName] = Field(default_factory=lambda: list(DEFAULT_ENABLED_TOOLS))
    shell_timeout_s: int = Field(default=120, gt=0)
    shell_max_output_chars: int = Field(default=30000, gt=0)
    grep_max_matches: int = Field(default=200, gt=0)
    office_view_max_rows: int = Field(default=500, gt=0)


class WebConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    search_provider: WebSearchProvider = "none"
    api_key_env: str = Field(default="TAVILY_API_KEY", min_length=1)
    base_url: str = ""
    timeout_s: int = Field(default=20, gt=0)
    max_results: int = Field(default=5, gt=0, le=20)
    max_content_chars: int = Field(default=30000, gt=0)

    @model_validator(mode="after")
    def _validate_backend_fields(self) -> WebConfig:
        if self.search_provider == "searxng" and not self.base_url.strip():
            raise ValueError("search_provider = searxng 时必须配置 base_url")
        return self


class MemoryConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    enabled: bool = True
    provider: Literal["none", "hindsight"] = "hindsight"
    base_url: str = "http://localhost:8888"
    api_key_env: str = "HINDSIGHT_API_KEY"
    bank: str = "auto"
    auto_recall: bool = True
    auto_retain: bool = True
    recall_budget: Literal["low", "mid", "high"] = "mid"
    recall_max_tokens: int = Field(default=4096, gt=0)
    retain_ai: bool = False


class ObservabilityConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    provider: Literal["none", "local", "langfuse"] = "local"
    capture_tool_io: bool = True
    redact: bool = True
    trace_dir: str = "~/.jackagent/traces"
    input_cost_per_1m_tokens: float = Field(default=0.0, ge=0)
    output_cost_per_1m_tokens: float = Field(default=0.0, ge=0)


class McpServerConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    enabled: bool = True
    transport: Literal["stdio", "streamable_http"] = "stdio"
    command: str = ""
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    cwd: str = ""
    url: str = ""
    headers: dict[str, str] = Field(default_factory=dict)
    timeout_s: float = Field(default=30.0, gt=0)
    risk: McpRisk = "write"
    tool_risks: dict[str, McpRisk] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_transport_fields(self) -> McpServerConfig:
        if self.transport == "stdio" and not self.command.strip():
            raise ValueError("stdio transport 必须配置 command")
        if self.transport == "streamable_http" and not self.url.strip():
            raise ValueError("streamable_http transport 必须配置 url")
        return self


class McpConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    servers: dict[str, McpServerConfig] = Field(default_factory=dict)

    @field_validator("servers")
    @classmethod
    def _validate_server_names(
        cls, value: dict[str, McpServerConfig]
    ) -> dict[str, McpServerConfig]:
        for name in value:
            if MCP_SERVER_NAME_PATTERN.fullmatch(name) is None:
                raise ValueError(f"server 名称 '{name}' 无效，只能包含字母、数字、下划线和连字符")
        return value


class Config(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    model: ModelConfig = Field(default_factory=ModelConfig)
    agent: AgentConfig = Field(default_factory=AgentConfig)
    tools: ToolsConfig = Field(default_factory=ToolsConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    web: WebConfig = Field(default_factory=WebConfig)
    observability: ObservabilityConfig = Field(default_factory=ObservabilityConfig)
    mcp: McpConfig = Field(default_factory=McpConfig)


DEFAULT_CONFIG_TOML = """\
# jackAgent 配置文件
# 优先级：命令行参数 > 项目级 .jackagent/config.toml > 全局 ~/.jackagent/config.toml > 内置默认值
# 列表字段（tools.enabled、agent.workspace_extra_dirs）由高优先级整体覆盖，不合并

[model]
provider = "deepseek"                  # deepseek | openai | anthropic | gemini | qwen | openrouter
                                       # ollama | openai_compatible | litellm | profile 名
name = "deepseek-chat"                 # 模型名称；各 provider 有默认值，显式配置优先
base_url = "https://api.deepseek.com"  # 接口地址；原生 SDK 可留空使用默认地址
api_key_env = "JACKAGENT_API_KEY"      # 通用模型 Key 环境变量，内置 provider 共用；留空表示无需 Key
context_window = 131072                # 上下文窗口大小，用于压缩阈值
supports_vision = false                # 是否支持视觉输入
temperature = 0.2                      # 采样温度（0..2）
max_output_tokens = 8192               # 单次最大输出 token 数
#
# 自定义 provider profile 示例：
# [model.profiles.my-llm]
# adapter = "openai"                   # openai | anthropic | gemini | litellm
# name = "my-model"
# base_url = "http://localhost:8000/v1"
# api_key_env = "MY_LLM_API_KEY"       # 留空表示无需 API Key
# context_window = 131072
# supports_vision = false
# max_output_tokens = 8192

[agent]
approval = "ask"                       # 审批策略：auto | ask | readonly
mode = "auto"                          # 模式：auto | code | office
workspace_extra_dirs = []              # 允许访问的工作区外目录

[tools]
enabled = ["fs", "shell", "office", "todo", "ask_user", "image", "memory", "mcp", "subagent", "web"]
shell_timeout_s = 120
shell_max_output_chars = 30000
grep_max_matches = 200
office_view_max_rows = 500

[web]
search_provider = "none"               # none | tavily | searxng；配置搜索后端后注册 web 分组工具
api_key_env = "TAVILY_API_KEY"         # tavily 使用，只存环境变量名，不存明文 key
base_url = ""                          # searxng 实例地址；tavily 留空使用默认 https://api.tavily.com
timeout_s = 20                         # 搜索与抓取请求超时（秒）
max_results = 5                        # web_search 默认返回结果数（1..20）
max_content_chars = 30000              # 外部内容返回上限，完整内容落盘到会话 outputs 目录

[memory]
enabled = true                         # false 等价于 provider = "none"
provider = "hindsight"                 # none | hindsight
base_url = "http://localhost:8888"     # Hindsight 服务地址
api_key_env = "HINDSIGHT_API_KEY"      # 可选，服务端开启鉴权时使用
bank = "auto"                          # auto（按 Workspace 派生）| 显式 bank id
auto_recall = true
auto_retain = true
recall_budget = "mid"                  # low | mid | high
recall_max_tokens = 4096
retain_ai = false                      # 是否同时保留助手回复

[observability]
provider = "local"                     # none | local | langfuse
capture_tool_io = true                 # 是否记录工具参数与输出
redact = true                          # 落盘/上报前统一脱敏
trace_dir = "~/.jackagent/traces"      # 本地 trace 输出目录
input_cost_per_1m_tokens = 0.0         # 输入 token 单价（每百万 token），0 表示未配置
output_cost_per_1m_tokens = 0.0        # 输出 token 单价（每百万 token），0 表示未配置

# [mcp]
# 通过 [mcp.servers.<name>] 声明 MCP server，name 只能包含字母、数字、下划线和连字符
# 工具分组固定为 mcp，工具名格式为 mcp__<server>__<tool>
# risk 为该 server 下工具的默认风险等级，tool_risks 可按原始工具名单独覆盖
# write / exec 风险的工具按 approval 策略审批：ask 需确认，readonly 隐藏，auto 直接执行
#
# 示例：Hindsight MCP 端点（streamable HTTP）
# {bank_id} 会替换为当前 Workspace 对应的 Memory Bank；${ENV_VAR} 从环境变量展开
# [mcp.servers.hindsight]
# enabled = true
# transport = "streamable_http"
# url = "http://localhost:8888/mcp/{bank_id}/"
# timeout_s = 30.0
# risk = "write"
#
# [mcp.servers.hindsight.headers]
# Authorization = "Bearer ${HINDSIGHT_API_KEY}"
#
# [mcp.servers.hindsight.tool_risks]
# recall = "readonly"
# reflect = "readonly"
#
# 示例：本地 stdio MCP server
# [mcp.servers.echo]
# enabled = true
# transport = "stdio"
# command = "python"
# args = ["-m", "my_mcp_server"]
# cwd = "."
# timeout_s = 30.0
# risk = "write"
#
# [mcp.servers.echo.env]
# MY_VAR = "${MY_VAR}"
"""


def global_config_path() -> Path:
    return Path.home() / GLOBAL_CONFIG_DIR / CONFIG_FILE_NAME


def find_project_config(cwd: Path) -> Path | None:
    for directory in (cwd, *cwd.parents):
        candidate = directory / PROJECT_CONFIG_DIR / CONFIG_FILE_NAME
        if candidate.is_file():
            return candidate
    return None


def load_config(
    cwd: Path | None = None,
    cli_overrides: Mapping[str, Any] | None = None,
) -> Config:
    base = Path.cwd() if cwd is None else cwd
    layers: list[tuple[str, Mapping[str, Any]]] = []

    global_path = global_config_path()
    if global_path.is_file():
        layers.append((str(global_path), _read_toml(global_path)))

    project_path = find_project_config(base)
    if project_path is not None:
        layers.append((str(project_path), _read_toml(project_path)))

    if cli_overrides:
        layers.append((CLI_OVERRIDE_SOURCE, cli_overrides))

    merged: dict[str, Any] = {}
    for source, raw in layers:
        merged = _deep_merge(merged, _validate_layer(raw, source))

    try:
        return Config.model_validate(merged, context={"layer": False})
    except ValidationError as exc:
        raise ConfigError(_format_validation_error("配置合并结果", exc)) from exc


def require_model_api_key(config: Config) -> str:
    return require_api_key_for_model(config.model)


def require_api_key_for_model(model: ModelConfig) -> str:
    env_var = model.api_key_env
    if not env_var:
        return ""
    value = os.environ.get(env_var, "")
    if not value.strip():
        raise MissingApiKeyError(env_var)
    return value


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path}: 无法读取配置文件：{exc}") from exc
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: TOML 语法错误：{exc}") from exc


def _validate_layer(raw: Mapping[str, Any], source: str) -> dict[str, Any]:
    try:
        return Config.model_validate(raw, context={"layer": True}).model_dump(exclude_unset=True)
    except ValidationError as exc:
        raise ConfigError(_format_validation_error(source, exc)) from exc


def _format_validation_error(source: str, exc: ValidationError) -> str:
    lines: list[str] = []
    for error in exc.errors():
        key = ".".join(str(part) for part in error["loc"])
        if error["type"] == "extra_forbidden":
            lines.append(f"{source}: 未知配置键 '{key}'")
        else:
            lines.append(f"{source}: 配置项 '{key}' 无效：{error['msg']}")
    return "\n".join(lines)


def _deep_merge(lower: Mapping[str, Any], higher: Mapping[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = dict(lower)
    for key, value in higher.items():
        current = merged.get(key)
        if isinstance(value, Mapping) and isinstance(current, Mapping):
            merged[key] = _deep_merge(current, value)
        else:
            merged[key] = value
    return merged
