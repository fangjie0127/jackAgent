from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from jackagent import cli as cli_module
from jackagent.cli import app
from jackagent.config import MemoryConfig
from jackagent.core.memory import MemoryService
from jackagent.security.trust import remember_project_trust
from jackagent.tools import office as office_module
from tests.unit.fakes import FakeHindsightClient, ScriptedChatModel

runner = CliRunner()
FIXTURE_SERVER = Path(__file__).resolve().parents[1] / "fixtures" / "mcp_echo_server.py"


def _patch_memory(monkeypatch: pytest.MonkeyPatch, fake_client: FakeHindsightClient) -> None:
    def factory(
        config: MemoryConfig,
        workspace: Path,
        *,
        client: Any = None,
        warn: Any = None,
        timeout: float = 10.0,
    ) -> MemoryService:
        return MemoryService(config, workspace, client=fake_client, warn=warn, timeout=timeout)

    monkeypatch.setattr(cli_module, "MemoryService", factory)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _write_trusted(path: Path, text: str) -> Path:
    written = _write(path, text)
    remember_project_trust(written)
    return written


def _write_config(workdir: Path, extra: str) -> None:
    _write_trusted(workdir / ".jackagent" / "config.toml", "[memory]\nenabled = false\n" + extra)


def _stdio_server_toml(name: str = "echo") -> str:
    return (
        f"[mcp.servers.{name}]\n"
        f"command = {json.dumps(sys.executable)}\n"
        f"args = [{json.dumps(str(FIXTURE_SERVER))}]\n"
        "timeout_s = 10.0\n"
    )


@pytest.fixture
def doctor_env(monkeypatch: pytest.MonkeyPatch, workdir: Path) -> Path:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")
    monkeypatch.setattr(
        cli_module,
        "build_chat_model",
        lambda model_config, api_key, model_name: ScriptedChatModel(script=[]),
    )
    monkeypatch.setattr(cli_module, "probe_connectivity", lambda model, env_var: None)
    monkeypatch.setattr(cli_module, "probe_tool_calling", lambda model, env_var: None)
    monkeypatch.setattr(office_module, "detect_headless_browser", lambda: "/usr/bin/google-chrome")
    return workdir


def test_doctor_reports_unreachable_mcp_server_as_warn(doctor_env: Path) -> None:
    _write_config(
        doctor_env,
        '[mcp.servers.bad]\ncommand = "/nonexistent/mcp-binary-for-test"\ntimeout_s = 3.0\n',
    )

    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 0
    assert "[WARN] MCP bad：" in result.stdout
    assert "已跳过该 server，不影响其他能力" in result.stdout
    assert "[FAIL]" not in result.stdout


def test_doctor_reports_healthy_stdio_mcp_server_as_ok(doctor_env: Path) -> None:
    _write_config(doctor_env, _stdio_server_toml("echo"))

    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 0
    assert "[OK] MCP echo：已连接，发现 " in result.stdout
    assert "mcp__echo__echo" in result.stdout
    assert "[WARN] MCP" not in result.stdout
    assert "[FAIL]" not in result.stdout


def test_doctor_omits_mcp_checks_when_no_servers_configured(doctor_env: Path) -> None:
    _write_config(doctor_env, "")

    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 0
    assert "MCP" not in result.stdout


def test_tools_command_lists_mcp_tools_when_configured(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    _patch_memory(monkeypatch, FakeHindsightClient())
    _write_trusted(workdir / ".jackagent" / "config.toml", _stdio_server_toml("echo"))

    result = runner.invoke(app, ["tools"])

    assert result.exit_code == 0
    tool_line = next(line for line in result.stdout.splitlines() if "mcp__echo__echo" in line)
    assert "mcp" in tool_line
    assert "write" in tool_line
    assert "启用" in tool_line


def test_tools_command_survives_unavailable_mcp_server(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    _patch_memory(monkeypatch, FakeHindsightClient())
    _write_trusted(
        workdir / ".jackagent" / "config.toml",
        '[mcp.servers.bad]\ncommand = "/nonexistent/mcp-binary-for-test"\ntimeout_s = 3.0\n',
    )

    result = runner.invoke(app, ["tools"])

    assert result.exit_code == 0
    assert "read_file" in result.stdout
    assert "警告：MCP server bad 不可用" in result.stderr
    assert "已跳过该 server，其余能力不受影响。" in result.stderr
