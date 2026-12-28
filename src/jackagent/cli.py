from __future__ import annotations

import functools
import json
import os
import platform
import shutil
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import IntEnum, StrEnum
from pathlib import Path
from typing import Annotated, Any, ParamSpec, TypeVar

import typer
from rich.console import Console
from rich.table import Table
from typer.core import TyperGroup

from jackagent import __version__
from jackagent.config import (
    CONFIG_FILE_NAME,
    DEFAULT_CONFIG_TOML,
    PROJECT_CONFIG_DIR,
    PROJECT_CONFIG_TOML,
    Config,
    ConfigError,
    GlobalOnlyConfigKeyError,
    global_config_path,
    inspect_project_trust,
    load_config,
    project_config_changes,
    require_api_key_for_model,
    require_model_api_key,
)
from jackagent.core.memory import (
    BANK_SOURCE_LABELS,
    GOVERNANCE_PREVIEW_CHARS,
    MAX_GOVERNANCE_LIMIT,
    GovernanceAdapterState,
    MemoryCapabilityReport,
    MemoryDiagnostics,
    MemoryService,
    memory_enabled,
    resolve_bank_with_source,
    sanitize_memory_value,
    validate_memory_id,
)
from jackagent.core.memory_governance import (
    MemoryDeleteResult,
    MemoryGovernanceValidationError,
    MemoryListResult,
    MemoryPurgeResult,
)
from jackagent.core.model import (
    ModelError,
    build_chat_model,
    probe_connectivity,
    probe_tool_calling,
)
from jackagent.core.observability import (
    estimate_cost,
    load_trace_records,
    probe_langfuse_connection,
    resolve_trace_dir,
    summarize_trace,
)
from jackagent.core.runner import SessionRuntime
from jackagent.core.session import (
    SESSION_ID_PATTERN,
    ApprovalRecord,
    AssistantMessageRecord,
    MemoryDeleteRecord,
    MemoryPurgeRecord,
    MemoryRecallRecord,
    Session,
    SessionError,
    SessionRecord,
    SessionStore,
    SummaryRecord,
    ToolCallRecord,
    ToolResultRecord,
    UserMessageRecord,
)
from jackagent.core.skills import Mode
from jackagent.mcp import McpManager, McpServerStatus
from jackagent.security.policy import ApprovalCallback, ApprovalError, ApprovalPolicy
from jackagent.security.redact import redact_mapping, redact_string
from jackagent.security.trust import (
    ProjectTrust,
    TrustChoice,
    TrustStatus,
    TrustStore,
    TrustStoreError,
    remember_project_trust,
)
from jackagent.tools import office as office_tools
from jackagent.tools.ask_user import non_interactive_ask
from jackagent.tools.registry import ToolRegistry
from jackagent.tools.web import web_availability, web_tools_available
from jackagent.ui.approval import make_approval_callback
from jackagent.ui.render import JsonRenderer, Renderer, TextRenderer
from jackagent.ui.repl import run_repl
from jackagent.ui.trust import (
    TRUSTED_HINT,
    TRUSTED_WITH_CLI_HINT,
    format_config_changes,
    interactive_trust_confirmation,
)


class ExitCode(IntEnum):
    OK = 0
    ERROR = 1
    USAGE = 2
    INTERRUPTED = 130


class OutputFormat(StrEnum):
    TEXT = "text"
    JSON = "json"


MEMORY_GOVERNANCE_MODEL = "memory-governance"

P = ParamSpec("P")
T = TypeVar("T")


def _handle_errors(func: Callable[P, T]) -> Callable[P, T]:
    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
        try:
            return func(*args, **kwargs)
        except GlobalOnlyConfigKeyError as exc:
            typer.echo(f"项目配置包含不允许的键：{exc}", err=True)
            raise typer.Exit(int(ExitCode.USAGE)) from None
        except ConfigError as exc:
            typer.echo(f"配置错误：{exc}", err=True)
            raise typer.Exit(int(ExitCode.USAGE)) from None
        except SessionError as exc:
            typer.echo(f"会话错误：{exc}", err=True)
            raise typer.Exit(int(ExitCode.USAGE)) from None
        except KeyboardInterrupt:
            typer.echo("已中断。", err=True)
            raise typer.Exit(int(ExitCode.INTERRUPTED)) from None

    return wrapper


_ROOT_VALUE_OPTIONS = frozenset(
    {"--model", "--provider", "--resume", "--output-format", "--approval", "--mode"}
)


def _first_positional(args: list[str]) -> str | None:
    skip_next = False
    for arg in args:
        if skip_next:
            skip_next = False
            continue
        if arg == "--":
            return None
        if arg.startswith("-"):
            if arg in _ROOT_VALUE_OPTIONS:
                skip_next = True
            continue
        return arg
    return None


class RootGroup(TyperGroup):
    def parse_args(self, ctx: Any, args: list[str]) -> list[str]:
        first = _first_positional(args)
        ctx.allow_interspersed_args = first is None or first not in self.commands
        rest: list[str] = super().parse_args(ctx, args)
        protected = ctx._protected_args
        if protected and protected[0] not in self.commands:
            prompt_args: list[str] = [*protected, *ctx.args]
            ctx._protected_args = []
            ctx.args = prompt_args
            return prompt_args
        return rest


app = typer.Typer(
    name="jackagent",
    cls=RootGroup,
    help="jackAgent：通用型 CLI Agent，兼顾 coding 与日常办公任务。",
    add_completion=False,
    no_args_is_help=False,
    subcommand_metavar="[PROMPT] COMMAND [ARGS]...",
)
config_app = typer.Typer(help="查看与初始化配置。", add_completion=False)
app.add_typer(config_app, name="config")
memory_app = typer.Typer(help="查看与查询长期记忆（Hindsight）。", add_completion=False)
app.add_typer(memory_app, name="memory")
sessions_app = typer.Typer(help="管理会话。", add_completion=False)
app.add_typer(sessions_app, name="sessions")


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"jackagent {__version__}")
        raise typer.Exit(int(ExitCode.OK))


@app.callback(invoke_without_command=True)
@_handle_errors
def root(
    ctx: typer.Context,
    model: Annotated[
        str | None,
        typer.Option("--model", help="临时覆盖模型（仅当前会话，不写回配置）。"),
    ] = None,
    provider: Annotated[
        str | None,
        typer.Option("--provider", help="临时覆盖模型 provider 或 profile 名称（不写回配置）。"),
    ] = None,
    resume: Annotated[
        str | None,
        typer.Option("--resume", help="恢复指定 Session（沿用会话记录的 Workspace）。"),
    ] = None,
    continue_: Annotated[
        bool,
        typer.Option("--continue", help="继续当前 Workspace 的最近会话。"),
    ] = False,
    output_format: Annotated[
        OutputFormat,
        typer.Option("--output-format", help="输出格式：text | json。"),
    ] = OutputFormat.TEXT,
    approval: Annotated[
        ApprovalPolicy | None,
        typer.Option("--approval", help="审批策略：auto | ask | readonly（覆盖配置）。"),
    ] = None,
    mode: Annotated[
        Mode | None,
        typer.Option(
            "--mode",
            help="模式：auto | code | office（只选择 Skill 提示词，不改变可用工具）。",
        ),
    ] = None,
    no_memory: Annotated[
        bool,
        typer.Option(
            "--no-memory",
            help="本次运行跳过长期记忆的 recall 与 retain，且不注册 memory 工具。",
        ),
    ] = False,
    no_trace: Annotated[
        bool,
        typer.Option("--no-trace", help="本次运行禁用本地 trace 记录。"),
    ] = False,
    trust_project_config: Annotated[
        bool,
        typer.Option(
            "--trust-project-config",
            help="本次运行信任项目级 .jackagent/config.toml（不写入信任记录）。",
        ),
    ] = False,
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            callback=_version_callback,
            is_eager=True,
            help="显示版本号并退出。",
        ),
    ] = False,
) -> None:
    ctx.obj = _RootOptions(trust_project_config=trust_project_config, approval=approval)
    if ctx.invoked_subcommand is not None:
        return
    prompt = " ".join(ctx.args) if ctx.args else None
    if resume is not None and continue_:
        typer.echo("参数错误：--resume 与 --continue 不能同时使用。", err=True)
        raise typer.Exit(int(ExitCode.USAGE))
    agent_overrides: dict[str, Any] = {}
    if approval is not None:
        agent_overrides["approval"] = approval.value
    if mode is not None:
        agent_overrides["mode"] = mode.value
    model_overrides: dict[str, Any] = {}
    if provider is not None:
        model_overrides["provider"] = provider
    overrides: dict[str, Any] = {}
    if model_overrides:
        overrides["model"] = model_overrides
    if agent_overrides:
        overrides["agent"] = agent_overrides
    trust = _resolve_project_trust(
        trust_project_config=trust_project_config,
        interactive=_is_interactive(output_format),
        cli_overrides=overrides or None,
    )
    config = load_config(cli_overrides=overrides or None, project_trust=trust)
    api_key = require_model_api_key(config)
    renderer: Renderer = JsonRenderer() if output_format is OutputFormat.JSON else TextRenderer()
    session = _resolve_session(
        SessionStore(),
        config,
        resume=resume,
        continue_=continue_,
        new_session_model=model or config.model.name,
    )
    effective_model = model or session.meta.model
    memory = None if no_memory else _build_memory_service(config, Path(session.meta.cwd))
    runtime: SessionRuntime | None = None
    try:
        runtime = SessionRuntime(
            config=config,
            session=session,
            model_name=effective_model,
            model_factory=lambda name: build_chat_model(config.model, api_key, name),
            model_builder=lambda model_config, name: build_chat_model(
                model_config, require_api_key_for_model(model_config), name
            ),
            ask=_make_ask_callback(),
            memory=memory,
            approve=_make_approval_callback(),
            trace_enabled=not no_trace,
        )
        if prompt is not None:
            if _run_one_shot(runtime, renderer, prompt) != int(ExitCode.OK):
                raise typer.Exit(int(ExitCode.ERROR))
            return
        run_repl(
            runtime,
            renderer,
            use_prompt_toolkit=output_format is OutputFormat.TEXT,
            project_trust=trust,
        )
    finally:
        if runtime is not None:
            runtime.close()
        if memory is not None:
            memory.close()


def _resolve_session(
    store: SessionStore,
    config: Config,
    *,
    resume: str | None,
    continue_: bool,
    new_session_model: str,
) -> Session:
    current_cwd = Path.cwd().resolve()
    if resume is not None:
        session = store.load(resume)
        if Path(session.meta.cwd) != current_cwd:
            typer.echo(
                f"注意：会话 {session.meta.id} 的 Workspace 为 {session.meta.cwd}，"
                f"当前目录为 {current_cwd}。",
                err=True,
            )
        return session
    if continue_:
        latest = store.find_latest(
            cwd=current_cwd,
            workspace_extra_dirs=config.agent.workspace_extra_dirs,
        )
        if latest is not None:
            return store.load(latest.id)
        typer.echo("当前 Workspace 没有可继续的会话，已新建会话。", err=True)
    return store.create(
        cwd=current_cwd,
        workspace_extra_dirs=config.agent.workspace_extra_dirs,
        model=new_session_model,
    )


def _warn_stderr(message: str) -> None:
    typer.echo(f"警告：{message}", err=True)


@dataclass(frozen=True)
class _RootOptions:
    trust_project_config: bool = False
    approval: ApprovalPolicy | None = None


@dataclass(frozen=True)
class _ConfigLoad:
    config: Config
    project_trust: ProjectTrust | None


def _is_interactive(output_format: OutputFormat) -> bool:
    return output_format is OutputFormat.TEXT and sys.stdin.isatty()


def _trust_project_config_flag(ctx: typer.Context) -> bool:
    options = ctx.obj
    return isinstance(options, _RootOptions) and options.trust_project_config


def _with_root_approval(
    ctx: typer.Context, overrides: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    """子命令用的命令行覆盖：根命令上的 --approval 并进 overrides。"""
    options = ctx.obj
    approval = options.approval if isinstance(options, _RootOptions) else None
    if approval is None:
        return overrides
    agent = dict((overrides or {}).get("agent") or {})
    agent["approval"] = approval.value
    return {**(overrides or {}), "agent": agent}


def _load_config(
    ctx: typer.Context,
    cli_overrides: dict[str, Any] | None = None,
) -> _ConfigLoad:
    trust = inspect_project_trust(Path.cwd(), trust_this_run=_trust_project_config_flag(ctx))
    if trust is not None and not trust.loads_config:
        _warn_stderr(_project_ignored_hint(trust))
    overrides = _with_root_approval(ctx, cli_overrides)
    return _ConfigLoad(load_config(cli_overrides=overrides, project_trust=trust), trust)


def _resolve_project_trust(
    *,
    trust_project_config: bool,
    interactive: bool,
    cli_overrides: Mapping[str, Any] | None,
) -> ProjectTrust | None:
    trust = inspect_project_trust(Path.cwd(), trust_this_run=trust_project_config)
    if trust is None or trust.loads_config:
        return trust
    if not interactive:
        _warn_stderr(_project_ignored_hint(trust))
        return trust
    changes = project_config_changes(raw=trust.raw, cli_overrides=cli_overrides)
    choice = interactive_trust_confirmation(trust, changes, cli_overrides=cli_overrides)
    if choice is TrustChoice.REMEMBER:
        trusted = _remember_project_trust(trust.path, raw=trust.raw)
        typer.echo(f"已信任并记住项目配置：{trusted.path}（改动后需重新确认）。", err=True)
        return trusted
    if choice is TrustChoice.THIS_RUN:
        return ProjectTrust(trust.path, TrustStatus.THIS_RUN, raw=trust.raw)
    _warn_stderr(_project_ignored_hint(trust))
    return trust


def _project_ignored_hint(trust: ProjectTrust) -> str:
    reason = "在上次信任后有改动" if trust.status is TrustStatus.CHANGED else "尚未信任"
    return (
        f"项目配置 {trust.path} {reason}，本次已忽略，仅使用全局配置与默认值。"
        "确认无误后可执行 jackagent config trust，或使用 --trust-project-config 仅本次信任。"
    )


def _remember_project_trust(path: Path, *, raw: bytes | None = None) -> ProjectTrust:
    try:
        return remember_project_trust(path, raw=raw)
    except TrustStoreError as exc:
        raise ConfigError(str(exc)) from exc


def _remove_project_trust(path: Path) -> bool:
    try:
        return TrustStore().remove(path)
    except TrustStoreError as exc:
        raise ConfigError(str(exc)) from exc


def _build_memory_service(config: Config, workspace: Path) -> MemoryService | None:
    if not memory_enabled(config.memory):
        return None
    service = MemoryService(config.memory, workspace, warn=_warn_stderr)
    if not service.probe():
        service.close()
        return None
    return service


def _probe_memory_available(config: Config) -> bool:
    if not memory_enabled(config.memory):
        return False
    service = MemoryService(config.memory, Path.cwd(), warn=_warn_stderr, timeout=3.0)
    try:
        return service.probe()
    finally:
        service.close()


def _make_ask_callback() -> Callable[[str, list[str] | None], str]:
    if not sys.stdin.isatty():
        return non_interactive_ask

    def ask(question: str, options: list[str] | None) -> str:
        sys.stderr.write(f"\n[提问] {question}\n")
        if options:
            for index, option in enumerate(options, start=1):
                sys.stderr.write(f"  {index}. {option}\n")
        sys.stderr.write("> ")
        sys.stderr.flush()
        line = sys.stdin.readline()
        if line == "":
            return non_interactive_ask(question, options)
        return line.strip()

    return ask


def _make_approval_callback() -> ApprovalCallback:
    return make_approval_callback()


def _run_one_shot(runtime: SessionRuntime, renderer: Renderer, prompt: str) -> int:
    try:
        for event in runtime.run_turn(prompt):
            renderer.on_event(event)
    except (ModelError, ApprovalError):
        return int(ExitCode.ERROR)
    return int(ExitCode.OK)


@app.command("tools")
@_handle_errors
def tools_command(ctx: typer.Context) -> None:
    config = _load_config(ctx).config
    mcp = McpManager(config, Path.cwd(), warn=_warn_stderr)
    try:
        try:
            specs = mcp.load_tools()
        except Exception as exc:
            _warn_stderr(f"MCP 工具加载失败：{exc}")
            specs = []
        registry = ToolRegistry.resolve(
            config,
            memory_available=_probe_memory_available(config),
            office_available=office_tools.office_tools_available(
                config.tools.shell_env_passthrough
            ),
            mcp_tools=[spec.meta for spec in specs],
            web_available=web_tools_available(config),
        )
    finally:
        mcp.close()
    table = Table(title="工具列表")
    table.add_column("分组")
    table.add_column("工具")
    table.add_column("风险等级")
    table.add_column("启用状态")
    for entry in registry.entries():
        table.add_row(
            entry.meta.group,
            entry.meta.name,
            entry.meta.risk.value,
            "启用" if entry.enabled else "未启用",
        )
    Console(width=120).print(table)


@sessions_app.command("list")
@_handle_errors
def sessions_list() -> None:
    sessions = SessionStore().list_sessions()
    if not sessions:
        typer.echo("暂无会话。")
        return
    for meta in sessions:
        typer.echo(f"{meta.id}  {meta.model}  {meta.created_at}  {meta.cwd}")


@sessions_app.command("show")
@_handle_errors
def sessions_show(session_id: Annotated[str, typer.Argument(help="要查看的会话 ID。")]) -> None:
    session = SessionStore().load(session_id)
    meta = session.meta
    extra_dirs = "、".join(meta.workspace_extra_dirs) or "无"
    typer.echo(f"会话 ID：{meta.id}")
    typer.echo(f"Workspace：{meta.cwd}")
    typer.echo(f"额外目录：{extra_dirs}")
    typer.echo(f"模型：{meta.model}")
    typer.echo(f"创建时间：{meta.created_at}")
    typer.echo(f"记录数：{len(session.records)}")
    records = session.records
    if not records:
        typer.echo("暂无记录。")
        return
    typer.echo("")
    for record in records:
        typer.echo(_format_session_record(record))


def _format_session_record(record: SessionRecord) -> str:
    if isinstance(record, UserMessageRecord):
        return f"{record.ts} [用户] {record.content}"
    if isinstance(record, AssistantMessageRecord):
        return f"{record.ts} [助手] {record.content}"
    if isinstance(record, ToolCallRecord):
        args = json.dumps(record.args, ensure_ascii=False, sort_keys=True)
        return f"{record.ts} [工具调用] {record.name} {args}"
    if isinstance(record, ToolResultRecord):
        status = "成功" if record.ok else "失败"
        return f"{record.ts} [工具结果] {record.name} {status}：{record.summary}"
    if isinstance(record, ApprovalRecord):
        return f"{record.ts} [审批] {record.call_id} {record.decision}"
    if isinstance(record, SummaryRecord):
        return f"{record.ts} [摘要] {record.content}"
    if isinstance(record, MemoryRecallRecord):
        return (
            f"{record.ts} [记忆检索] bank={_format_governance_value(record.bank)} "
            f"hits={record.hits} injected_chars={record.injected_chars} "
            f"query={_format_governance_value(record.query)}"
        )
    if isinstance(record, MemoryDeleteRecord):
        detail = (
            f" detail={_format_governance_value(record.detail)}"
            if record.detail is not None
            else ""
        )
        return (
            f"{record.ts} [记忆删除] bank={_format_governance_value(record.bank)} "
            f"memory_id={_format_governance_value(record.memory_id)} "
            f"document_id={_format_governance_value(record.document_id or 'none')} "
            f"result={record.result} "
            f"units={record.memory_units_deleted}{detail}"
        )
    if isinstance(record, MemoryPurgeRecord):
        detail = (
            f" detail={_format_governance_value(record.detail)}"
            if record.detail is not None
            else ""
        )
        return (
            f"{record.ts} [记忆清空] bank={_format_governance_value(record.bank)} "
            f"result={record.result}{detail}"
        )
    operation = (
        f" operation_id={_format_governance_value(record.operation_id)}"
        if record.operation_id is not None
        else ""
    )
    return (
        f"{record.ts} [记忆写入] bank={_format_governance_value(record.bank)} "
        f"chars={record.chars}{operation}"
    )


def _format_governance_value(value: str) -> str:
    return redact_string(sanitize_memory_value(value))


def _echo_memory_list(result: MemoryListResult, *, search: bool) -> None:
    if result.state != "available":
        reason = result.reason or "unknown"
        state = "不支持" if result.state == "unsupported" else "不可用"
        typer.echo(f"长期记忆查询失败：{state}（{reason}）。")
        return
    shown = len(result.entries)
    if search:
        if shown == 0:
            typer.echo(f"Memory Bank：{result.bank}")
            typer.echo("未找到相关记忆。")
            return
        typer.echo(f"找到 {shown} 条相关记忆：")
        for index, entry in enumerate(result.entries, start=1):
            source = _format_governance_value(entry.source or "unknown")
            timestamp = _format_governance_value(entry.timestamp or "unknown")
            preview = _format_governance_value(entry.text[:GOVERNANCE_PREVIEW_CHARS])
            typer.echo(
                f"{index}. [memory id={_format_governance_value(entry.id)} "
                f"source={source} time={timestamp}] {preview}"
            )
        return
    typer.echo(f"Memory Bank：{_format_governance_value(result.bank)}")
    typer.echo(f"共 {result.total} 条记忆（显示 {shown} 条）：")
    for index, entry in enumerate(result.entries, start=1):
        source = _format_governance_value(entry.source or "unknown")
        timestamp = _format_governance_value(entry.timestamp or "unknown")
        document = _format_governance_value(entry.document_id or "unknown")
        preview = _format_governance_value(entry.text[:GOVERNANCE_PREVIEW_CHARS])
        typer.echo(
            f"{index}. [id={_format_governance_value(entry.id)} source={source} "
            f"time={timestamp} document={document}]"
        )
        typer.echo(f"   {preview}")


def _confirm_memory_mutation(*, yes: bool, detail: str, prompt: str) -> bool:
    typer.echo(detail)
    if yes:
        return True
    if not sys.stdin.isatty():
        raise typer.Exit(int(ExitCode.USAGE))
    return typer.confirm(prompt, default=False, abort=False)


def _echo_memory_delete(result: MemoryDeleteResult) -> None:
    memory_id = _format_governance_value(result.memory_id)
    if result.result in {"invalidated", "already_invalidated"}:
        if result.result == "invalidated":
            typer.echo(f"已从活跃召回移除 1 条记忆：{memory_id}。")
        else:
            typer.echo(f"该记忆此前已从活跃召回移除：{memory_id}。")
        typer.echo("提供方保留审计副本。")
        return
    reason_value = _format_governance_value(result.reason or "unknown")
    if result.result == "not_found":
        typer.echo(f"未找到要删除的记忆：{memory_id}（{reason_value}）。")
    elif result.result == "not_curatable":
        typer.echo(f"记忆不可整理：{memory_id}（{reason_value}）。")
    elif result.result == "unsupported":
        typer.echo(f"删除不支持：{memory_id}（{reason_value}）。")
    elif result.result == "unavailable":
        typer.echo(f"删除不可用：{memory_id}（{reason_value}）。")
    else:
        typer.echo(f"删除结果不一致：{memory_id}（{reason_value}）。")


def _create_governance_session(config: Config) -> Session:
    return SessionStore(trace_dir=resolve_trace_dir(config.observability)).create(
        cwd=Path.cwd(),
        workspace_extra_dirs=config.agent.workspace_extra_dirs,
        model=MEMORY_GOVERNANCE_MODEL,
    )


def _create_governance_session_or_exit(config: Config) -> Session:
    try:
        return _create_governance_session(config)
    except OSError as exc:
        typer.echo(f"审计会话创建失败：{exc}", err=True)
        raise typer.Exit(int(ExitCode.ERROR)) from exc


def _audit_memory_delete(session: Session, result: MemoryDeleteResult) -> None:
    try:
        session.append_memory_delete(
            bank=result.bank,
            memory_id=result.memory_id,
            document_id=result.document_id,
            result=result.result,
            memory_units_deleted=result.memory_units_deleted,
            detail=result.reason,
        )
    except OSError as exc:
        _audit_failed_exit(exc)


def _audit_failed_exit(exc: OSError) -> None:
    typer.echo(f"后端操作可能已完成，但审计写入失败：{exc}", err=True)
    raise typer.Exit(int(ExitCode.ERROR)) from exc


def _audit_memory_purge(session: Session, result: MemoryPurgeResult) -> None:
    try:
        session.append_memory_purge(
            bank=result.bank,
            result=result.result,
            detail=result.reason,
        )
    except OSError as exc:
        _audit_failed_exit(exc)


def _echo_memory_purge(result: MemoryPurgeResult) -> None:
    reason = f"（{result.reason}）" if result.reason is not None else ""
    if result.result == "purged":
        typer.echo(f"已清空 Memory Bank：{_format_governance_value(result.bank)}。")
    elif result.result == "unsupported":
        typer.echo(f"清空不支持{reason}。")
    else:
        typer.echo(f"清空不可用{reason}。")


@sessions_app.command("delete")
@_handle_errors
def sessions_delete(
    ctx: typer.Context,
    session_id: Annotated[str, typer.Argument(help="要删除的会话 ID。")],
) -> None:
    config = _load_config(ctx).config
    SessionStore(trace_dir=resolve_trace_dir(config.observability)).delete(session_id)
    typer.echo(f"已删除会话：{session_id}")


@app.command("stats")
@_handle_errors
def stats_command(
    ctx: typer.Context,
    session: Annotated[
        str | None,
        typer.Option("--session", help="只统计指定会话的 trace。"),
    ] = None,
) -> None:
    if session is not None and not SESSION_ID_PATTERN.match(session):
        raise SessionError(f"会话 ID 无效：{session}")
    config = _load_config(ctx).config
    trace_dir = resolve_trace_dir(config.observability)
    records = load_trace_records(trace_dir, session)
    if not records:
        typer.echo("暂无 trace 记录。")
        return
    summary = summarize_trace(records)
    typer.echo("统计范围：全部会话" if session is None else f"统计范围：会话 {session}")
    typer.echo(f"会话数：{summary.sessions}")
    typer.echo(f"Turn 数：{summary.turns}（耗时 {summary.turn_duration_ms} ms）")
    typer.echo(f"模型调用：{summary.model_calls}（耗时 {summary.model_duration_ms} ms）")
    typer.echo(f"工具调用：{summary.tool_calls}（耗时 {summary.tool_duration_ms} ms）")
    typer.echo(f"审批：{summary.approvals}（耗时 {summary.approval_duration_ms} ms）")
    typer.echo(f"记忆操作：{summary.memory_calls}（耗时 {summary.memory_duration_ms} ms）")
    typer.echo(f"压缩：{summary.compactions}（耗时 {summary.compaction_duration_ms} ms）")
    typer.echo(
        f"Token：输入 {summary.input_tokens}，输出 {summary.output_tokens}，"
        f"合计 {summary.input_tokens + summary.output_tokens}"
    )
    cost = estimate_cost(summary, config.observability)
    suffix = ""
    if (
        config.observability.input_cost_per_1m_tokens == 0
        and config.observability.output_cost_per_1m_tokens == 0
    ):
        suffix = "（未配置单价，默认按 0 计）"
    typer.echo(f"费用估算：{cost:.4f}{suffix}")


@config_app.command("init")
@_handle_errors
def config_init(
    project: Annotated[
        bool,
        typer.Option("--project", help="写入当前目录的项目级配置 .jackagent/config.toml。"),
    ] = False,
) -> None:
    target = Path.cwd() / PROJECT_CONFIG_DIR / CONFIG_FILE_NAME if project else global_config_path()
    if target.exists():
        raise ConfigError(f"{target} 已存在，拒绝覆盖。")
    target.parent.mkdir(parents=True, exist_ok=True)
    template = PROJECT_CONFIG_TOML if project else DEFAULT_CONFIG_TOML
    target.write_text(template, encoding="utf-8")
    typer.echo(f"已生成配置文件：{target}")


@config_app.command("path")
@_handle_errors
def config_path(ctx: typer.Context) -> None:
    typer.echo(f"全局配置：{global_config_path()}")
    trust = inspect_project_trust(Path.cwd(), trust_this_run=_trust_project_config_flag(ctx))
    if trust is None:
        typer.echo("项目配置：未找到")
        return
    typer.echo(f"项目配置：{trust.path}（{trust.label}）")


@config_app.command("show")
@_handle_errors
def config_show(ctx: typer.Context) -> None:
    loaded = _load_config(ctx)
    if loaded.project_trust is not None:
        trust = loaded.project_trust
        suffix = "" if trust.loads_config else "，已忽略"
        typer.echo(f"项目配置：{trust.path}（{trust.label}{suffix}）", err=True)
    data = redact_mapping(loaded.config.model_dump(mode="json"))
    typer.echo(json.dumps(data, ensure_ascii=False, indent=2))


@config_app.command("trust")
@_handle_errors
def config_trust(ctx: typer.Context) -> None:
    trust = inspect_project_trust(Path.cwd())
    if trust is None:
        raise ConfigError("当前目录及其父目录未找到项目级配置 .jackagent/config.toml")
    overrides = _with_root_approval(ctx)
    changes = project_config_changes(raw=trust.raw, cli_overrides=overrides)
    trusted = _remember_project_trust(trust.path, raw=trust.raw)
    typer.echo(f"已信任项目配置：{trusted.path}")
    typer.echo(TRUSTED_WITH_CLI_HINT if overrides else TRUSTED_HINT)
    for line in format_config_changes(changes, cli_overrides=overrides):
        typer.echo(line)


@config_app.command("untrust")
@_handle_errors
def config_untrust() -> None:
    trust = inspect_project_trust(Path.cwd())
    if trust is None:
        raise ConfigError("当前目录及其父目录未找到项目级配置 .jackagent/config.toml")
    if not _remove_project_trust(trust.path):
        typer.echo(f"项目配置未被信任，无需取消：{trust.path}")
        return
    typer.echo(f"已取消信任项目配置：{trust.path}")


@dataclass(frozen=True)
class _Check:
    label: str
    ok: bool
    detail: str
    warn: bool = False


def _check_python() -> _Check:
    version = platform.python_version()
    ok = sys.version_info >= (3, 11)
    return _Check("Python", ok, f"{version}（要求 >= 3.11）")


def _check_config(config: Config, trust: ProjectTrust | None) -> _Check:
    global_path = global_config_path()
    global_state = "已存在" if global_path.is_file() else "不存在"
    project_state = f"{trust.path}（{trust.label}）" if trust is not None else "未找到"
    detail = (
        f"模型 {config.model.provider}/{config.model.name}；"
        f"全局 {global_path}（{global_state}）；项目 {project_state}"
    )
    return _Check("配置", True, detail)


def _check_project_trust(trust: ProjectTrust | None) -> _Check | None:
    if trust is None or trust.loads_config:
        return None
    return _Check(
        "项目配置",
        False,
        f"{trust.path}（{trust.label}）已忽略；确认无误后执行 jackagent config trust，"
        "或在交互式会话中确认",
        warn=True,
    )


def _check_api_key(config: Config) -> _Check:
    env_var = config.model.api_key_env
    if not env_var:
        return _Check("模型 API Key", True, "当前 provider 无需 API Key")
    if os.environ.get(env_var, "").strip():
        return _Check("模型 API Key", True, f"环境变量 {env_var} 已设置")
    return _Check(
        "模型 API Key",
        False,
        f"环境变量 {env_var} 未设置，请执行 export {env_var}=...",
    )


def _model_api_key_for_check(config: Config) -> tuple[str, str]:
    env_var = config.model.api_key_env
    if not env_var:
        return "", ""
    api_key = os.environ.get(env_var, "").strip()
    if not api_key:
        return "", f"环境变量 {env_var} 未设置，无法检查"
    return api_key, ""


def _check_model_connectivity(config: Config) -> _Check:
    env_var = config.model.api_key_env
    api_key, problem = _model_api_key_for_check(config)
    if problem:
        return _Check("模型连通性", False, problem)
    try:
        model = build_chat_model(config.model, api_key, config.model.name)
        probe_connectivity(model, env_var)
    except (ConfigError, ModelError) as exc:
        return _Check("模型连通性", False, str(exc))
    return _Check("模型连通性", True, f"{config.model.provider}/{config.model.name} 可连接")


def _check_model_tool_calling(config: Config) -> _Check:
    env_var = config.model.api_key_env
    api_key, problem = _model_api_key_for_check(config)
    if problem:
        return _Check("模型工具调用", False, problem)
    try:
        model = build_chat_model(config.model, api_key, config.model.name)
        probe_tool_calling(model, env_var)
    except (ConfigError, ModelError) as exc:
        return _Check("模型工具调用", False, str(exc))
    return _Check(
        "模型工具调用",
        True,
        f"{config.model.provider}/{config.model.name} 支持工具调用",
    )


def _check_officecli(config: Config) -> _Check:
    info = office_tools.detect_officecli(config.tools.shell_env_passthrough)
    if info is None:
        return _Check(
            "officecli",
            False,
            "未在 PATH 中找到 officecli；office 分组工具不会注册，其余能力不受影响",
            warn=True,
        )
    if not info.supported:
        return _Check(
            "officecli",
            False,
            f"版本 {info.version or '未知'} 低于最低要求 "
            f"{office_tools.MIN_OFFICECLI_VERSION_TEXT}；"
            "office 分组工具不会注册，其余能力不受影响",
            warn=True,
        )
    return _Check("officecli", True, f"{info.path}（版本 {info.version}）")


def _check_headless_browser() -> _Check:
    browser = office_tools.detect_headless_browser()
    if browser is None:
        return _Check(
            "headless 浏览器",
            False,
            "未找到 Chrome/Chromium 等浏览器；office_render 的 PNG 渲染会降级为 HTML，"
            "其余能力不受影响",
            warn=True,
        )
    return _Check("headless 浏览器", True, f"{browser}（支持 office_render PNG 渲染）")


def _check_git() -> _Check:
    git_path = shutil.which("git")
    if git_path is None:
        return _Check("git", False, "未在 PATH 中找到 git")
    return _Check("git", True, git_path)


def _check_web(config: Config) -> _Check | None:
    if "web" not in config.tools.enabled:
        return None
    availability = web_availability(config)
    if availability.available:
        return _Check("web", True, availability.detail)
    return _Check(
        "web",
        False,
        f"{availability.detail}；web 分组工具不会注册，其余能力不受影响",
        warn=True,
    )


def _check_memory(config: Config, service: MemoryService | None = None) -> _Check:
    if not memory_enabled(config.memory):
        return _Check("长期记忆", True, "未启用")
    if service is None:
        owned = MemoryService(config.memory, Path.cwd(), timeout=3.0)
        try:
            return _check_memory(config, owned)
        finally:
            owned.close()
    conn = service.check_connection()
    if not conn.ok:
        return _Check(
            "长期记忆",
            False,
            f"Hindsight 不可达（{config.memory.base_url}）：{conn.detail}；不影响对话",
            warn=True,
        )
    version = conn.version or "未知"
    bank = service.check_bank()
    if bank.exists is True:
        return _Check(
            "长期记忆",
            True,
            f"Hindsight 已连接（API {version}），Memory Bank {service.bank_id} 正常",
        )
    if bank.exists is False:
        return _Check(
            "长期记忆",
            True,
            f"Hindsight 已连接（API {version}），Memory Bank {service.bank_id} 尚未创建",
        )
    return _Check(
        "长期记忆",
        False,
        f"Hindsight 已连接（API {version}），Memory Bank {service.bank_id} 状态未知：{bank.detail}",
        warn=True,
    )


def _governance_capability_check(capabilities: MemoryCapabilityReport) -> _Check:
    if capabilities.list_search == "runtime_proven":
        destructive_detail: dict[GovernanceAdapterState, str] = {
            "adapter_supported": "删除/清空为适配器支持，未在线验证",
            "unsupported": "删除/清空不受适配器支持",
            "unknown": "删除/清空支持未确认",
        }
        return _Check(
            "治理能力",
            True,
            f"列表/搜索已在线验证；{destructive_detail[capabilities.destructive]}",
        )
    if capabilities.list_search == "unsupported":
        return _Check(
            "治理能力",
            False,
            f"当前 provider 不支持列表/搜索（{capabilities.detail}）",
            warn=True,
        )
    return _Check(
        "治理能力",
        False,
        f"列表/搜索支持未确认：{capabilities.detail}",
        warn=True,
    )


def _memory_diagnostic_checks(config: Config, service: MemoryService) -> list[_Check]:
    report: MemoryDiagnostics = service.diagnose()
    identity = report.bank_identity
    connection = report.connection
    bank = report.bank
    checks = [
        _Check(
            "Bank 身份",
            True,
            f"{identity.bank_id}（{BANK_SOURCE_LABELS[identity.source]}）",
        ),
    ]
    if connection.ok:
        version = connection.version or "未知"
        checks.append(_Check("Hindsight 服务", True, f"可达（API {version}）"))
    else:
        checks.append(
            _Check(
                "Hindsight 服务",
                False,
                f"不可达（{config.memory.base_url}）：{connection.detail}；不影响对话",
                warn=True,
            )
        )
    if bank.exists is True:
        checks.append(_Check("Bank 状态", True, "正常"))
    elif bank.exists is False:
        checks.append(_Check("Bank 状态", True, "尚未创建"))
    else:
        checks.append(_Check("Bank 状态", False, f"未知：{bank.detail}", warn=True))
    checks.append(_governance_capability_check(report.capabilities))
    if connection.ok:
        checks.append(_Check("Memory 降级", True, "未触发"))
    else:
        checks.append(
            _Check(
                "Memory 降级",
                False,
                "Hindsight 不可达，recall/retain 将降级跳过，对话继续",
                warn=True,
            )
        )
    return checks


def _memory_section_checks(config: Config) -> list[_Check]:
    if not memory_enabled(config.memory):
        identity = resolve_bank_with_source(config.memory, Path.cwd())
        unchecked = [
            _Check("Hindsight 服务", True, "未启用（未检查）"),
            _Check("Bank 状态", True, "未启用（未检查）"),
            _Check("治理能力", True, "未启用（未检查）"),
            _Check("Memory 降级", True, "未启用（未检查）"),
        ]
        return [
            _Check("长期记忆", True, "未启用"),
            _Check(
                "Bank 身份",
                True,
                f"{identity.bank_id}（{BANK_SOURCE_LABELS[identity.source]}）",
            ),
            *unchecked,
        ]
    service = MemoryService(config.memory, Path.cwd(), timeout=3.0)
    try:
        return [
            _check_memory(config, service),
            *_memory_diagnostic_checks(config, service),
        ]
    finally:
        service.close()


def _check_langfuse(config: Config) -> _Check | None:
    if config.observability.provider != "langfuse":
        return None
    status = probe_langfuse_connection()
    if status.ok:
        return _Check("Langfuse", True, status.detail)
    return _Check("Langfuse", False, status.detail, warn=True)


def _check_mcp(config: Config) -> list[_Check]:
    enabled = [name for name, server in config.mcp.servers.items() if server.enabled]
    if not enabled:
        return []
    manager = McpManager(config, Path.cwd(), warn=lambda _message: None, timeout_cap=5.0)
    try:
        try:
            manager.load_tools()
            statuses = manager.statuses()
        except Exception as exc:
            detail = " ".join(str(exc).split()) or type(exc).__name__
            statuses = [
                McpServerStatus(name=name, ok=False, detail=detail, tools=()) for name in enabled
            ]
    finally:
        manager.close()
    checks: list[_Check] = []
    for status in statuses:
        if status.ok:
            tools = "、".join(status.tools) if status.tools else "无"
            checks.append(
                _Check(
                    f"MCP {status.name}",
                    True,
                    f"已连接，发现 {len(status.tools)} 个工具：{tools}",
                )
            )
            continue
        checks.append(
            _Check(
                f"MCP {status.name}",
                False,
                f"{status.detail}；已跳过该 server，不影响其他能力",
                warn=True,
            )
        )
    return checks


@app.command("doctor")
@_handle_errors
def doctor(ctx: typer.Context) -> None:
    loaded = _load_config(ctx)
    config = loaded.config
    trust = loaded.project_trust
    checks = [_check_python(), _check_config(config, trust)]
    project_trust_check = _check_project_trust(trust)
    if project_trust_check is not None:
        checks.append(project_trust_check)
    checks.extend(
        [
            _check_api_key(config),
            _check_model_connectivity(config),
            _check_model_tool_calling(config),
        ]
    )
    checks.extend(_memory_section_checks(config))
    checks.extend(
        [
            _check_officecli(config),
            _check_headless_browser(),
            _check_git(),
        ]
    )
    web_check = _check_web(config)
    if web_check is not None:
        checks.append(web_check)
    langfuse_check = _check_langfuse(config)
    if langfuse_check is not None:
        checks.append(langfuse_check)
    checks.extend(_check_mcp(config))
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


@memory_app.command("status")
@_handle_errors
def memory_status(ctx: typer.Context) -> None:
    config = _load_config(ctx).config
    workspace = Path.cwd()
    bank_identity = resolve_bank_with_source(config.memory, workspace)
    bank = bank_identity.bank_id
    enabled = memory_enabled(config.memory)
    if enabled:
        typer.echo(f"长期记忆：已启用（provider = {config.memory.provider}）")
    else:
        typer.echo(f"长期记忆：未启用（provider = {config.memory.provider}）")
    typer.echo(f"服务地址：{config.memory.base_url}")
    typer.echo(f"Memory Bank：{bank}")
    typer.echo(f"Bank 来源：{BANK_SOURCE_LABELS[bank_identity.source]}")
    if not enabled:
        typer.echo("连接状态：未检查（长期记忆未启用）")
        return
    service = MemoryService(config.memory, workspace, warn=_warn_stderr)
    try:
        conn = service.check_connection()
        if not conn.ok:
            typer.echo(f"连接状态：不可达（{conn.detail}）")
            typer.echo("Bank 状态：未检查")
            return
        version = conn.version or "未知"
        typer.echo(f"连接状态：已连接（API {version}）")
        bank_status = service.check_bank()
        if bank_status.exists is True:
            typer.echo(f"Bank 状态：正常（{bank}）")
        elif bank_status.exists is False:
            typer.echo("Bank 状态：尚未创建（首次 retain 后自动创建）")
        else:
            typer.echo(f"Bank 状态：未知（{bank_status.detail}）")
    finally:
        service.close()


@memory_app.command("search")
@_handle_errors
def memory_search(
    ctx: typer.Context,
    query: Annotated[str, typer.Argument(help="查询内容。")],
    limit: Annotated[int, typer.Option("--limit", help="返回条数上限。")] = 100,
) -> None:
    config = _load_config(ctx).config
    if not memory_enabled(config.memory):
        typer.echo("长期记忆未启用，无法查询。", err=True)
        raise typer.Exit(int(ExitCode.ERROR))
    if not query.strip():
        typer.echo("查询不能为空。", err=True)
        raise typer.Exit(int(ExitCode.USAGE))
    if limit < 1 or limit > MAX_GOVERNANCE_LIMIT:
        typer.echo(f"limit 必须在 1 到 {MAX_GOVERNANCE_LIMIT} 之间。", err=True)
        raise typer.Exit(int(ExitCode.USAGE))
    service = MemoryService(config.memory, Path.cwd(), warn=_warn_stderr)
    try:
        result = service.list_memories(search_query=query, limit=limit, offset=0)
    finally:
        service.close()
    _echo_memory_list(result, search=True)
    if result.state != "available":
        raise typer.Exit(int(ExitCode.ERROR))


@memory_app.command("list")
@_handle_errors
def memory_list(
    ctx: typer.Context,
    limit: Annotated[int, typer.Option("--limit", help="返回条数上限。")] = 100,
    offset: Annotated[int, typer.Option("--offset", help="返回起始偏移。")] = 0,
) -> None:
    config = _load_config(ctx).config
    if not memory_enabled(config.memory):
        typer.echo("长期记忆未启用，无法查询。", err=True)
        raise typer.Exit(int(ExitCode.ERROR))
    if limit < 1 or limit > MAX_GOVERNANCE_LIMIT or offset < 0:
        typer.echo("分页参数无效。", err=True)
        raise typer.Exit(int(ExitCode.USAGE))
    service = MemoryService(config.memory, Path.cwd(), warn=_warn_stderr)
    try:
        result = service.list_memories(search_query="", limit=limit, offset=offset)
    except MemoryGovernanceValidationError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(int(ExitCode.USAGE)) from None
    finally:
        service.close()
    _echo_memory_list(result, search=False)
    if result.state != "available":
        raise typer.Exit(int(ExitCode.ERROR))


@memory_app.command("delete")
@_handle_errors
def memory_delete(
    ctx: typer.Context,
    memory_id: Annotated[str, typer.Argument(help="要删除的 Memory ID。")],
    yes: Annotated[bool, typer.Option("--yes", help="跳过交互确认。")] = False,
) -> None:
    config = _load_config(ctx).config
    if not memory_enabled(config.memory):
        typer.echo("长期记忆未启用，无法删除。", err=True)
        raise typer.Exit(int(ExitCode.ERROR))
    try:
        resolved_id = validate_memory_id(memory_id)
    except MemoryGovernanceValidationError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(int(ExitCode.USAGE)) from None

    service = MemoryService(config.memory, Path.cwd(), warn=_warn_stderr)
    try:
        confirmed = _confirm_memory_mutation(
            yes=yes,
            detail=(
                f"Memory Bank：{service.bank_id}\n"
                f"删除目标 Memory ID：{sanitize_memory_value(resolved_id)}"
            ),
            prompt=f"确认删除 Memory {sanitize_memory_value(resolved_id)}？",
        )
        if not confirmed:
            typer.echo("已取消。")
            return
        audit_session = _create_governance_session_or_exit(config)
        result = service.delete_memory(resolved_id)
    finally:
        service.close()
    _echo_memory_delete(result)
    _audit_memory_delete(audit_session, result)
    if result.result not in {"invalidated", "already_invalidated"}:
        raise typer.Exit(int(ExitCode.ERROR))


@memory_app.command("clear")
@_handle_errors
def memory_clear(
    ctx: typer.Context,
    yes: Annotated[bool, typer.Option("--yes", help="跳过交互确认。")] = False,
) -> None:
    config = _load_config(ctx).config
    if not memory_enabled(config.memory):
        typer.echo("长期记忆未启用，无法清空。", err=True)
        raise typer.Exit(int(ExitCode.ERROR))

    service = MemoryService(config.memory, Path.cwd(), warn=_warn_stderr)
    try:
        confirmed = _confirm_memory_mutation(
            yes=yes,
            detail=f"Memory Bank：{service.bank_id}\n将删除整个 Memory Bank。",
            prompt=f"确认清空 Memory Bank {service.bank_id}？",
        )
        if not confirmed:
            typer.echo("已取消。")
            return
        audit_session = _create_governance_session_or_exit(config)
        result = service.purge_bank()
    finally:
        service.close()
    _echo_memory_purge(result)
    _audit_memory_purge(audit_session, result)
    if result.result != "purged":
        raise typer.Exit(int(ExitCode.ERROR))
