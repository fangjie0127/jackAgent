from __future__ import annotations

import functools
import json
import os
import platform
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from typing import Annotated, ParamSpec, TypeVar

import typer

from jackagent import __version__
from jackagent.config import (
    CONFIG_FILE_NAME,
    DEFAULT_CONFIG_TOML,
    PROJECT_CONFIG_DIR,
    Config,
    ConfigError,
    find_project_config,
    global_config_path,
    load_config,
    require_model_api_key,
)
from jackagent.security.redact import redact_mapping


class ExitCode(IntEnum):
    OK = 0
    ERROR = 1
    USAGE = 2
    INTERRUPTED = 130


P = ParamSpec("P")
T = TypeVar("T")


def _handle_errors(func: Callable[P, T]) -> Callable[P, T]:
    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
        try:
            return func(*args, **kwargs)
        except ConfigError as exc:
            typer.echo(f"配置错误：{exc}", err=True)
            raise typer.Exit(int(ExitCode.USAGE)) from None
        except KeyboardInterrupt:
            typer.echo("已中断。", err=True)
            raise typer.Exit(int(ExitCode.INTERRUPTED)) from None

    return wrapper


app = typer.Typer(
    name="jackagent",
    help="jackAgent：通用型 CLI Agent，兼顾 coding 与日常办公任务。",
    add_completion=False,
    no_args_is_help=False,
)
config_app = typer.Typer(help="查看与初始化配置。", add_completion=False)
app.add_typer(config_app, name="config")


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"jackagent {__version__}")
        raise typer.Exit(int(ExitCode.OK))


@app.callback(invoke_without_command=True)
@_handle_errors
def root(
    ctx: typer.Context,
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
    if ctx.invoked_subcommand is not None:
        return
    config = load_config()
    require_model_api_key(config)
    typer.echo("jackAgent 已就绪。交互式 REPL 将在 M1 版本提供。")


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
    target.write_text(DEFAULT_CONFIG_TOML, encoding="utf-8")
    typer.echo(f"已生成配置文件：{target}")


@config_app.command("path")
@_handle_errors
def config_path() -> None:
    typer.echo(f"全局配置：{global_config_path()}")
    project_path = find_project_config(Path.cwd())
    if project_path is None:
        typer.echo("项目配置：未找到")
    else:
        typer.echo(f"项目配置：{project_path}")


@config_app.command("show")
@_handle_errors
def config_show() -> None:
    config = load_config()
    data = redact_mapping(config.model_dump(mode="json"))
    typer.echo(json.dumps(data, ensure_ascii=False, indent=2))


@dataclass(frozen=True)
class _Check:
    label: str
    ok: bool
    detail: str


def _check_python() -> _Check:
    version = platform.python_version()
    ok = sys.version_info >= (3, 11)
    return _Check("Python", ok, f"{version}（要求 >= 3.11）")


def _check_config(config: Config) -> _Check:
    global_path = global_config_path()
    global_state = "已存在" if global_path.is_file() else "不存在"
    project_path = find_project_config(Path.cwd())
    project_state = str(project_path) if project_path is not None else "未找到"
    detail = (
        f"模型 {config.model.provider}/{config.model.name}；"
        f"全局 {global_path}（{global_state}）；项目 {project_state}"
    )
    return _Check("配置", True, detail)


def _check_api_key(config: Config) -> _Check:
    env_var = config.model.api_key_env
    if os.environ.get(env_var, "").strip():
        return _Check("模型 API Key", True, f"环境变量 {env_var} 已设置")
    return _Check(
        "模型 API Key",
        False,
        f"环境变量 {env_var} 未设置，请执行 export {env_var}=...",
    )


def _check_git() -> _Check:
    git_path = shutil.which("git")
    if git_path is None:
        return _Check("git", False, "未在 PATH 中找到 git")
    return _Check("git", True, git_path)


@app.command("doctor")
@_handle_errors
def doctor() -> None:
    config = load_config()
    checks = [
        _check_python(),
        _check_config(config),
        _check_api_key(config),
        _check_git(),
    ]
    for check in checks:
        status = "[OK]" if check.ok else "[FAIL]"
        typer.echo(f"{status} {check.label}：{check.detail}")
    if not all(check.ok for check in checks):
        raise typer.Exit(int(ExitCode.ERROR))
