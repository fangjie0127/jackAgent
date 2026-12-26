from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from jackagent.cli import app

README_PATH = Path(__file__).resolve().parents[2] / "README.md"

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
