from __future__ import annotations

import re
from pathlib import Path

from typer.testing import CliRunner

from jackagent.cli import app
from jackagent.security.env import filter_subprocess_env
from jackagent.security.shell import INTERPRETER_PROGRAMS

README_PATH = Path(__file__).resolve().parents[2] / "README.md"
PROGRAM_LIST_HEADING = "**没有「记住」选项的程序**（完整清单，不区分大小写）："

ROOT_OPTIONS = (
    "--model",
    "--resume",
    "--continue",
    "--output-format",
    "--approval",
    "--mode",
    "--no-memory",
    "--no-trace",
    "--trust-project-config",
    "--version",
)
ROOT_COMMANDS = ("tools", "stats", "doctor", "config", "memory", "sessions")
SUBCOMMANDS = {
    "config": ("init", "path", "show", "trust", "untrust"),
    "memory": ("status", "search"),
    "sessions": ("list", "show", "delete"),
}


def test_readme_covers_cli_help() -> None:
    readme = README_PATH.read_text(encoding="utf-8")
    runner = CliRunner()

    root_help = runner.invoke(app, ["--help"])
    assert root_help.exit_code == 0
    for option in ROOT_OPTIONS:
        assert option in root_help.output
        assert option in readme
    for command in ROOT_COMMANDS:
        assert command in root_help.output
        assert f"jackagent {command}" in readme

    for group, subcommands in SUBCOMMANDS.items():
        group_help = runner.invoke(app, [group, "--help"])
        assert group_help.exit_code == 0
        for subcommand in subcommands:
            assert subcommand in group_help.output
            assert f"jackagent {group} {subcommand}" in readme


def test_readme_covers_install_command() -> None:
    readme = README_PATH.read_text(encoding="utf-8")
    assert "uv tool install" in readme


def test_readme_lists_every_non_rememberable_program() -> None:
    readme = README_PATH.read_text(encoding="utf-8")
    lines = [line for line in readme.splitlines() if line.startswith(PROGRAM_LIST_HEADING)]
    assert len(lines) == 1

    listed = re.findall(r"`([^`]+)`", lines[0].removeprefix(PROGRAM_LIST_HEADING))

    assert {name.lower() for name in listed} == INTERPRETER_PROGRAMS
    assert len(listed) == len(INTERPRETER_PROGRAMS)
    assert "git" not in listed


ADR_PATH = Path(__file__).resolve().parents[2] / (
    "docs/adr/0005-project-config-trust-and-remember-granularity.md"
)
UNINTERCEPTED_WRITINGS = (
    "`python -c`",
    "`find -delete`",
    "`find -exec`",
    "`xargs rm`",
    "`cp`",
    "`dd`",
    "`truncate`",
    "`sed -i`",
    "`ln`",
    "`tar`",
    "`curl -o`",
    "`git config --global`",
    "$RM -rf",
    "`rm`",
    "$(echo rm) -rf",
)
# 引号里的操作符被当成真的重定向：这是多问一句的误报，不是漏判。
QUOTED_OPERATOR_WRITING = 'grep ">" /etc/hosts'
# eval 的参数文本与 shell -c 的字面量代码会判断：README 要写明，并且不再列进不拦清单。
JUDGED_NESTED_CODE = (
    "`eval 'rm -rf /etc/hosts'`",
    "`bash -c 'rm -rf /etc/hosts'`",
)


def test_readme_states_path_interception_is_best_effort_and_lists_what_it_misses() -> None:
    readme = README_PATH.read_text(encoding="utf-8")

    assert "尽力而为的静态解析，不是安全边界" in readme
    for writing in UNINTERCEPTED_WRITINGS:
        assert writing in readme, writing
    assert QUOTED_OPERATOR_WRITING in readme


def test_readme_states_literal_shell_code_is_judged_and_no_longer_lists_it_as_missed() -> None:
    readme = README_PATH.read_text(encoding="utf-8")

    for writing in JUDGED_NESTED_CODE:
        assert writing in readme, writing
    missed = readme.split("不在拦截范围内", 1)[1].split("需要严格隔离时", 1)[0]
    assert "`sh -c`" not in missed


def test_readme_states_shell_env_passthrough_matches_whole_names_only() -> None:
    readme = README_PATH.read_text(encoding="utf-8")
    env = {"FOO_KEY": "1", "foo_key": "2", "BAR_KEY": "3"}

    assert "精确匹配、区分大小写，不支持通配符" in readme
    assert filter_subprocess_env(env, ("FOO_KEY",)) == {"FOO_KEY": "1"}
    assert filter_subprocess_env(env, ("*_KEY", "FOO_")) == {}


def test_adr_states_the_trust_store_is_not_locked() -> None:
    adr = ADR_PATH.read_text(encoding="utf-8")

    assert "信任库读写没有加锁" in adr
    assert "并发" in adr
