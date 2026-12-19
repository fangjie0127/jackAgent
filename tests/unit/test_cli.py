from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from jackagent import __version__
from jackagent.cli import app
from jackagent.config import Config, global_config_path, load_config

runner = CliRunner()


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_version_flag(workdir: Path) -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.stdout


def test_help_lists_commands(workdir: Path) -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "config" in result.stdout
    assert "doctor" in result.stdout


def test_python_m_version(workdir: Path) -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "jackagent", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0
    assert __version__ in completed.stdout


def test_config_path_reports_global_and_missing_project(workdir: Path) -> None:
    result = runner.invoke(app, ["config", "path"])
    assert result.exit_code == 0
    assert str(global_config_path()) in result.stdout
    assert "未找到" in result.stdout


def test_config_path_reports_discovered_project(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _write(workdir / ".jackagent" / "config.toml", "")
    nested = workdir / "a" / "b"
    nested.mkdir(parents=True)
    monkeypatch.chdir(nested)
    result = runner.invoke(app, ["config", "path"])
    assert result.exit_code == 0
    assert str(project) in result.stdout


def test_config_init_creates_global_file(workdir: Path) -> None:
    target = global_config_path()
    assert not target.exists()
    result = runner.invoke(app, ["config", "init"])
    assert result.exit_code == 0
    assert target.is_file()
    assert str(target) in result.stdout
    assert load_config() == Config()


def test_config_init_project_creates_file(workdir: Path) -> None:
    result = runner.invoke(app, ["config", "init", "--project"])
    target = workdir / ".jackagent" / "config.toml"
    assert result.exit_code == 0
    assert target.is_file()
    assert str(target) in result.stdout
    assert load_config() == Config()


def test_config_init_refuses_overwrite(workdir: Path) -> None:
    original = '[model]\nname = "custom"\n'
    target = _write(global_config_path(), original)
    result = runner.invoke(app, ["config", "init"])
    assert result.exit_code == 2
    assert str(target) in result.stderr
    assert "已存在" in result.stderr
    assert target.read_text(encoding="utf-8") == original


def test_config_show_precedence_and_list_replacement(home_dir: Path, workdir: Path) -> None:
    _write(
        global_config_path(),
        '[model]\nname = "global-model"\ntemperature = 0.5\n[tools]\nenabled = ["fs", "shell"]\n',
    )
    _write(
        workdir / ".jackagent" / "config.toml",
        '[model]\nname = "project-model"\n[tools]\nenabled = ["todo"]\n',
    )
    result = runner.invoke(app, ["config", "show"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert data["model"]["name"] == "project-model"
    assert data["model"]["temperature"] == 0.5
    assert data["tools"]["enabled"] == ["todo"]
    assert data["model"]["api_key_env"] == "DEEPSEEK_API_KEY"


def test_config_show_redacts_sensitive_values(workdir: Path) -> None:
    _write(
        workdir / ".jackagent" / "config.toml",
        '[model]\nbase_url = "https://user:secret@proxy.example.com/v1"\n'
        'name = "sk-1234567890abcdef"\n',
    )
    result = runner.invoke(app, ["config", "show"])
    assert result.exit_code == 0
    assert "secret" not in result.stdout
    assert "sk-1234567890abcdef" not in result.stdout
    data = json.loads(result.stdout)
    assert data["model"]["base_url"] == "https://***@proxy.example.com/v1"
    assert data["model"]["name"] == "***"
    assert data["model"]["api_key_env"] == "DEEPSEEK_API_KEY"


def test_config_show_unknown_key_exits_2(workdir: Path) -> None:
    project = _write(workdir / ".jackagent" / "config.toml", "[model]\nbogus = 1\n")
    result = runner.invoke(app, ["config", "show"])
    assert result.exit_code == 2
    assert str(project) in result.stderr
    assert "model.bogus" in result.stderr
    assert result.stdout == ""


def test_config_show_type_error_exits_2(workdir: Path) -> None:
    project = _write(workdir / ".jackagent" / "config.toml", '[tools]\nshell_timeout_s = "abc"\n')
    result = runner.invoke(app, ["config", "show"])
    assert result.exit_code == 2
    assert str(project) in result.stderr
    assert "tools.shell_timeout_s" in result.stderr


def test_config_show_invalid_toml_exits_2(workdir: Path) -> None:
    project = _write(workdir / ".jackagent" / "config.toml", "[model\nname =")
    result = runner.invoke(app, ["config", "show"])
    assert result.exit_code == 2
    assert str(project) in result.stderr


def test_root_without_api_key_exits_2(workdir: Path) -> None:
    result = runner.invoke(app, [])
    assert result.exit_code == 2
    assert "export DEEPSEEK_API_KEY=" in result.stderr
    assert "REPL" not in result.stdout
    assert "已就绪" not in result.stdout


def test_root_with_api_key_exits_0(monkeypatch: pytest.MonkeyPatch, workdir: Path) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "dummy")
    result = runner.invoke(app, [])
    assert result.exit_code == 0
    assert "REPL" in result.stdout


def test_doctor_all_checks_pass(monkeypatch: pytest.MonkeyPatch, workdir: Path) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "dummy")
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0
    assert "[OK] Python" in result.stdout
    assert "[OK] 配置" in result.stdout
    assert "[OK] 模型 API Key" in result.stdout
    assert "[OK] git" in result.stdout
    assert "[FAIL]" not in result.stdout


def test_doctor_missing_api_key_fails(workdir: Path) -> None:
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 1
    assert "[FAIL] 模型 API Key" in result.stdout
    assert "export DEEPSEEK_API_KEY=" in result.stdout


def test_doctor_missing_git_fails(monkeypatch: pytest.MonkeyPatch, workdir: Path) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "dummy")
    monkeypatch.setenv("PATH", "")
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 1
    assert "[FAIL] git" in result.stdout


def test_doctor_invalid_config_exits_2(workdir: Path) -> None:
    _write(workdir / ".jackagent" / "config.toml", "[model]\nbogus = 1\n")
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 2
    assert "model.bogus" in result.stderr


def test_unknown_option_exits_2(workdir: Path) -> None:
    result = runner.invoke(app, ["--unknown-option"])
    assert result.exit_code == 2
