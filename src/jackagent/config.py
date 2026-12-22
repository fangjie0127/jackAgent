from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

GLOBAL_CONFIG_DIR = ".jackagent"
PROJECT_CONFIG_DIR = ".jackagent"
CONFIG_FILE_NAME = "config.toml"
CLI_OVERRIDE_SOURCE = "命令行参数"

ToolName = Literal[
    "fs", "shell", "office", "todo", "ask_user", "image", "memory", "subagent", "web"
]
DEFAULT_ENABLED_TOOLS: tuple[ToolName, ...] = (
    "fs",
    "shell",
    "office",
    "todo",
    "ask_user",
    "image",
    "memory",
)


class ConfigError(Exception):
    pass


class MissingApiKeyError(ConfigError):
    def __init__(self, env_var: str) -> None:
        self.env_var = env_var
        super().__init__(f"未设置模型 API Key 环境变量 {env_var}，请先执行：export {env_var}=...")


class ModelConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    provider: Literal["openai", "litellm"] = "openai"
    name: str = "deepseek-chat"
    base_url: str = "https://api.deepseek.com"
    api_key_env: str = Field(default="DEEPSEEK_API_KEY", min_length=1)
    context_window: int = Field(default=131072, gt=0)
    supports_vision: bool = False
    temperature: float = Field(default=0.2, ge=0, le=2)
    max_output_tokens: int = Field(default=8192, gt=0)


class AgentConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    approval: Literal["auto", "ask", "readonly"] = "ask"
    max_turns: int = Field(default=50, gt=0)
    mode: Literal["auto", "code", "office"] = "auto"
    workspace_extra_dirs: list[str] = Field(default_factory=list)


class ToolsConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    enabled: list[ToolName] = Field(default_factory=lambda: list(DEFAULT_ENABLED_TOOLS))
    shell_timeout_s: int = Field(default=120, gt=0)
    shell_max_output_chars: int = Field(default=30000, gt=0)
    read_file_max_lines: int = Field(default=2000, gt=0)
    grep_max_matches: int = Field(default=200, gt=0)
    office_view_max_rows: int = Field(default=500, gt=0)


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
    otlp_endpoint: str = ""
    input_cost_per_1m_tokens: float = Field(default=0.0, ge=0)
    output_cost_per_1m_tokens: float = Field(default=0.0, ge=0)


class UiConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    theme: str = "dark"
    show_tool_calls: bool = True
    stream: bool = True


class Config(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    model: ModelConfig = Field(default_factory=ModelConfig)
    agent: AgentConfig = Field(default_factory=AgentConfig)
    tools: ToolsConfig = Field(default_factory=ToolsConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    observability: ObservabilityConfig = Field(default_factory=ObservabilityConfig)
    ui: UiConfig = Field(default_factory=UiConfig)


DEFAULT_CONFIG_TOML = """\
# jackAgent 配置文件
# 优先级：命令行参数 > 项目级 .jackagent/config.toml > 全局 ~/.jackagent/config.toml > 内置默认值
# 列表字段（tools.enabled、agent.workspace_extra_dirs）由高优先级整体覆盖，不合并

[model]
provider = "openai"                    # openai（OpenAI 兼容接口）| litellm（需安装 litellm extra）
name = "deepseek-chat"                 # 模型名称
base_url = "https://api.deepseek.com"  # 兼容接口地址
api_key_env = "DEEPSEEK_API_KEY"       # 只存环境变量名，不存明文 key
context_window = 131072                # 上下文窗口大小，用于压缩阈值
supports_vision = false                # 是否支持视觉输入
temperature = 0.2                      # 采样温度（0..2）
max_output_tokens = 8192               # 单次最大输出 token 数

[agent]
approval = "ask"                       # 审批策略：auto | ask | readonly
max_turns = 50                         # 单次会话最大轮数
mode = "auto"                          # 模式：auto | code | office
workspace_extra_dirs = []              # 允许访问的工作区外目录

[tools]
enabled = ["fs", "shell", "office", "todo", "ask_user", "image", "memory"]
shell_timeout_s = 120
shell_max_output_chars = 30000
read_file_max_lines = 2000
grep_max_matches = 200
office_view_max_rows = 500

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
otlp_endpoint = ""                     # 可选 OTLP HTTP 端点
input_cost_per_1m_tokens = 0.0         # 输入 token 单价（每百万 token），0 表示未配置
output_cost_per_1m_tokens = 0.0        # 输出 token 单价（每百万 token），0 表示未配置

[ui]
theme = "dark"
show_tool_calls = true
stream = true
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
        return Config.model_validate(merged)
    except ValidationError as exc:
        raise ConfigError(_format_validation_error("配置合并结果", exc)) from exc


def require_model_api_key(config: Config) -> str:
    env_var = config.model.api_key_env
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
        return Config.model_validate(raw).model_dump(exclude_unset=True)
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
