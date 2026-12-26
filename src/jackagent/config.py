from __future__ import annotations

import os
import re
import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from jackagent.security.trust import (
    ConfigChange,
    ProjectTrust,
    TrustStatus,
    TrustStore,
    TrustStoreError,
    config_changes,
    project_trust,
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
MCP_SERVER_NAME_PATTERN = re.compile(r"[A-Za-z0-9_-]+")


class ConfigError(Exception):
    pass


class MissingApiKeyError(ConfigError):
    def __init__(self, env_var: str) -> None:
        self.env_var = env_var
        super().__init__(f"未设置模型 API Key 环境变量 {env_var}，请先执行：export {env_var}=...")


class GlobalOnlyConfigKeyError(ConfigError):
    # Why: 单独成类，CLI 才能用区别于「配置错误」的措辞说明这是信任边界而不是笔误。
    pass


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
    mode: Literal["auto", "code", "office"] = "auto"
    workspace_extra_dirs: list[str] = Field(default_factory=list)


class ToolsConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    enabled: list[ToolName] = Field(default_factory=lambda: list(DEFAULT_ENABLED_TOOLS))
    shell_timeout_s: int = Field(default=120, gt=0)
    shell_max_output_chars: int = Field(default=30000, gt=0)
    shell_env_passthrough: list[str] = Field(default_factory=list)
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


_SHELL_ENV_PASSTHROUGH_BLOCK = """\
# run_shell 启动的 shell 与 officecli 子进程不会继承名称含 KEY / SECRET / TOKEN / PASSWORD 的
# 环境变量，需要放行的变量名列在 shell_env_passthrough；MCP stdio server 不使用这份名单，
# 需要的变量写在 server 自己的 env 里；项目级配置不能设置此项
shell_env_passthrough = []
"""

DEFAULT_CONFIG_TOML = (
    """\
# jackAgent 配置文件
# 优先级：命令行参数 > 项目级 .jackagent/config.toml > 全局 ~/.jackagent/config.toml > 内置默认值
# 列表字段（tools.enabled、agent.workspace_extra_dirs）由高优先级整体覆盖，不合并
# 项目级配置默认不加载：确认信任后才生效（jackagent config trust），改动后需重新确认；
# 项目级配置只能收紧审批策略（readonly > ask > auto），放宽需使用命令行参数 --approval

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
mode = "auto"                          # 模式：auto | code | office
workspace_extra_dirs = []              # 允许访问的工作区外目录

[tools]
enabled = ["fs", "shell", "office", "todo", "ask_user", "image", "memory", "mcp", "subagent", "web"]
shell_timeout_s = 120
shell_max_output_chars = 30000
"""
    + _SHELL_ENV_PASSTHROUGH_BLOCK
    + """\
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
)

PROJECT_CONFIG_TOML = DEFAULT_CONFIG_TOML.replace(_SHELL_ENV_PASSTHROUGH_BLOCK, "")


def global_config_path() -> Path:
    return Path.home() / GLOBAL_CONFIG_DIR / CONFIG_FILE_NAME


def find_project_config(cwd: Path) -> Path | None:
    global_path = global_config_path().resolve()
    for directory in (cwd, *cwd.parents):
        candidate = directory / PROJECT_CONFIG_DIR / CONFIG_FILE_NAME
        if candidate.is_file() and candidate.resolve() != global_path:
            return candidate
    return None


def inspect_project_trust(
    cwd: Path | None = None,
    *,
    store: TrustStore | None = None,
    trust_this_run: bool = False,
) -> ProjectTrust | None:
    base = Path.cwd() if cwd is None else cwd
    project_path = find_project_config(base)
    if project_path is None:
        return None
    raw = _read_bytes(project_path)
    try:
        return project_trust(
            project_path,
            raw,
            TrustStore() if store is None else store,
            trust_this_run=trust_this_run,
        )
    except TrustStoreError as exc:
        raise ConfigError(str(exc)) from exc


def load_config(
    cwd: Path | None = None,
    cli_overrides: Mapping[str, Any] | None = None,
    *,
    project_trust: ProjectTrust | None = None,
) -> Config:
    base = Path.cwd() if cwd is None else cwd
    merged: dict[str, Any] = {}

    global_path = global_config_path()
    if global_path.is_file():
        merged = _deep_merge(merged, _validate_layer(_read_toml(global_path), str(global_path)))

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
            # Why: 命令行显式指定的审批策略优先级最高，项目层这一行不起作用，不必为它报错。
            if _nested_value(cli_overrides or {}, "agent", "approval") is None:
                _check_project_approval(merged, project_layer, source)
            _check_project_env_passthrough(project_layer, source)
            merged = _deep_merge(merged, project_layer)

    if cli_overrides:
        merged = _deep_merge(merged, _validate_layer(cli_overrides, CLI_OVERRIDE_SOURCE))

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


def project_config_changes(
    cwd: Path | None = None,
    *,
    raw: bytes | None = None,
    cli_overrides: Mapping[str, Any] | None = None,
) -> list[ConfigChange]:
    base = Path.cwd() if cwd is None else cwd
    project_path = find_project_config(base)
    if project_path is None:
        return []
    content = _read_bytes(project_path) if raw is None else raw
    # Why: 命令行给了审批策略时项目配置里的 agent.approval 不起作用，两次加载都带上它，
    # 放宽检查跳过，改动表里也只列这次运行真正生效的改动。
    without_project = load_config(
        base,
        cli_overrides,
        project_trust=ProjectTrust(project_path, TrustStatus.NONE),
    ).model_dump(mode="json")
    with_project = load_config(
        base,
        cli_overrides,
        project_trust=ProjectTrust(project_path, TrustStatus.THIS_RUN, raw=content),
    ).model_dump(mode="json")
    return config_changes(without_project, with_project)


def _read_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as exc:
        raise ConfigError(f"{path}: 无法读取配置文件：{exc}") from exc


def _read_toml(path: Path) -> dict[str, Any]:
    return _parse_toml(_read_bytes(path), str(path))


def _parse_toml(raw: bytes | None, source: str) -> dict[str, Any]:
    if raw is None:
        raise ConfigError(f"{source}: 缺少已校验的项目配置内容，无法加载")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ConfigError(f"{source}: 无法读取配置文件：{exc}") from exc
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{source}: TOML 语法错误：{exc}") from exc


def _is_current_project(trust_path: Path, base: Path) -> bool:
    current = find_project_config(base)
    return current is not None and current.resolve() == trust_path.expanduser().resolve()


def _warn(message: str) -> None:
    sys.stderr.write(f"警告：{message}\n")


APPROVAL_STRICTNESS: dict[str, int] = {"auto": 0, "ask": 1, "readonly": 2}


def _check_project_approval(
    merged: Mapping[str, Any],
    project_layer: Mapping[str, Any],
    source: str,
) -> None:
    project_approval = _nested_value(project_layer, "agent", "approval")
    if project_approval is None:
        return
    base_approval = _nested_value(merged, "agent", "approval") or AgentConfig().approval
    if APPROVAL_STRICTNESS[project_approval] < APPROVAL_STRICTNESS[base_approval]:
        raise ConfigError(
            f'{source}: 项目配置不能放宽审批策略（agent.approval = "{project_approval}"'
            f' 宽于全局配置或默认值的 "{base_approval}"），请删掉项目配置里的这一行；'
            "确需放宽时使用命令行参数 --approval"
        )


def _check_project_env_passthrough(project_layer: Mapping[str, Any], source: str) -> None:
    if _nested_value(project_layer, "tools", "shell_env_passthrough") is None:
        return
    raise GlobalOnlyConfigKeyError(
        f"{source} 的 tools.shell_env_passthrough 只能写在全局配置 ~/.jackagent/config.toml，"
        "不能出现在项目配置里（写成 [] 也不行）。"
        "它决定哪些凭据环境变量会传给 run_shell 与 officecli 子进程；"
        "项目配置跟随仓库分发，哪些凭据可以进入子进程必须由本机使用者决定，不能由仓库作者决定。"
        "请删除项目配置里的这一行，需要放行时写到全局配置。"
    )


def _nested_value(mapping: Mapping[str, Any], *keys: str) -> Any:
    current: Any = mapping
    for key in keys:
        if not isinstance(current, Mapping) or key not in current:
            return None
        current = current[key]
    return current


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
