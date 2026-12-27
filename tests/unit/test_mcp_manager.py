from __future__ import annotations

import hashlib
import json
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from jackagent.config import Config
from jackagent.core.memory import resolve_bank
from jackagent.mcp import McpManager
from jackagent.tools.registry import RiskLevel

FIXTURE_SERVER = Path(__file__).resolve().parents[1] / "fixtures" / "mcp_echo_server.py"


def _config(servers: dict[str, dict[str, Any]]) -> Config:
    return Config.model_validate({"mcp": {"servers": servers}})


def _stdio_server(**overrides: Any) -> dict[str, Any]:
    server: dict[str, Any] = {
        "command": sys.executable,
        "args": [str(FIXTURE_SERVER)],
        "timeout_s": 10.0,
    }
    server.update(overrides)
    return server


def _spec_by_original(manager: McpManager, original_name: str) -> Any:
    specs = manager.load_tools()
    return next(spec for spec in specs if spec.original_name == original_name)


def test_load_tools_discovers_stdio_tools_and_invokes(workdir: Path) -> None:
    config = _config({"echo": _stdio_server()})
    warnings: list[str] = []
    manager = McpManager(config, workdir, warn=warnings.append)
    try:
        specs = manager.load_tools()
        names = [spec.meta.name for spec in specs]
        assert names == [
            "mcp__echo__echo",
            "mcp__echo__add",
            "mcp__echo__fail",
            "mcp__echo__get_env",
            "mcp__echo__current_dir",
            "mcp__echo__no_doc",
            "mcp__echo__very_long_mcp_tool_name_that_exceeds_the_six_1bb0c805",
        ]
        assert all(spec.meta.group == "mcp" for spec in specs)
        assert all(spec.meta.risk is RiskLevel.WRITE for spec in specs)
        assert warnings == []

        echo = next(spec for spec in specs if spec.original_name == "echo")
        assert echo.meta.description == "原样返回输入文本。"
        assert echo.tool.invoke({"text": "你好"}) == "你好"
        add = next(spec for spec in specs if spec.original_name == "add")
        assert add.tool.invoke({"a": 2, "b": 3}) == "5"
        no_doc = next(spec for spec in specs if spec.original_name == "no_doc")
        assert no_doc.meta.description == "MCP 工具 no_doc（server: echo）"
        assert no_doc.tool.invoke({"text": "x"}) == "x"

        assert manager.call_tool("echo", "echo", {"text": "再次调用"}) == "再次调用"
        statuses = manager.statuses()
        assert len(statuses) == 1
        assert statuses[0].name == "echo"
        assert statuses[0].ok is True
        assert statuses[0].tools == tuple(names)
        assert manager.load_tools() == specs
    finally:
        manager.close()


def test_tool_name_truncation_and_risk_overrides(workdir: Path) -> None:
    config = _config(
        {
            "my-server_1": _stdio_server(
                risk="exec",
                tool_risks={"echo": "readonly", "add": "network"},
            )
        }
    )
    manager = McpManager(config, workdir, warn=lambda _: None)
    try:
        specs = manager.load_tools()
        by_original = {spec.original_name: spec for spec in specs}
        assert by_original["echo"].meta.risk is RiskLevel.READONLY
        assert by_original["echo"].meta.name == "mcp__my-server_1__echo"
        assert by_original["add"].meta.risk is RiskLevel.NETWORK
        assert by_original["fail"].meta.risk is RiskLevel.EXEC

        long_name = by_original[
            "very_long_mcp_tool_name_that_exceeds_the_sixty_four_character_limit"
        ]
        full = (
            "mcp__my-server_1__very_long_mcp_tool_name_that_exceeds_the_sixty_four_character_limit"
        )
        digest = hashlib.sha1(full.encode("utf-8")).hexdigest()[:8]
        assert len(long_name.meta.name) == 64
        assert long_name.meta.name.endswith(f"_{digest}")
    finally:
        manager.close()


def test_failed_server_warns_and_healthy_server_still_works(workdir: Path) -> None:
    config = _config(
        {
            "bad": {"command": "/nonexistent/mcp-binary-for-test", "timeout_s": 3.0},
            "echo": _stdio_server(),
        }
    )
    warnings: list[str] = []
    manager = McpManager(config, workdir, warn=warnings.append)
    try:
        specs = manager.load_tools()
        assert [spec.meta.name for spec in specs if spec.original_name == "echo"] == [
            "mcp__echo__echo"
        ]
        assert len(warnings) == 1
        assert warnings[0].startswith("MCP server bad 不可用：")
        assert "已跳过该 server，其余能力不受影响。" in warnings[0]

        statuses = manager.statuses()
        assert [status.name for status in statuses] == ["bad", "echo"]
        assert statuses[0].ok is False
        assert statuses[0].detail
        assert statuses[0].tools == ()
        assert statuses[1].ok is True
        assert "mcp__echo__echo" in statuses[1].tools

        echo = _spec_by_original(manager, "echo")
        assert echo.tool.invoke({"text": "仍然可用"}) == "仍然可用"
    finally:
        manager.close()


def test_timeout_cap_marks_slow_server_unavailable(workdir: Path) -> None:
    config = _config(
        {
            "slow": {
                "command": sys.executable,
                "args": ["-c", "import time; time.sleep(60)"],
                "timeout_s": 30.0,
            }
        }
    )
    warnings: list[str] = []
    manager = McpManager(config, workdir, warn=warnings.append, timeout_cap=0.5)
    started = time.monotonic()
    try:
        assert manager.load_tools() == []
    finally:
        manager.close()
    assert time.monotonic() - started < 10.0
    assert len(warnings) == 1
    assert "MCP server slow 不可用" in warnings[0]
    assert "超时" in warnings[0]
    statuses = manager.statuses()
    assert statuses[0].ok is False
    assert "超时" in statuses[0].detail


def test_result_formatting_handles_text_and_error_results(workdir: Path) -> None:
    config = _config({"echo": _stdio_server()})
    manager = McpManager(config, workdir, warn=lambda _: None)
    try:
        manager.load_tools()
        assert manager.call_tool("echo", "echo", {"text": "第一行\n第二行"}) == "第一行\n第二行"
        failed = json.loads(manager.call_tool("echo", "fail", {}))
        assert failed["ok"] is False
        assert "fail" in failed["error"]
        assert manager.call_tool("echo", "echo", {"text": "x"})
        assert json.loads(manager.call_tool("echo", "echo", {"text": 123}))["ok"] is False
        assert json.loads(manager.call_tool("missing", "echo", {}))["ok"] is False
    finally:
        manager.close()


def test_stdio_env_and_relative_cwd_expansion(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub = workdir / "server-dir"
    sub.mkdir()
    monkeypatch.setenv("MCP_GREETING", "你好 MCP")
    config = _config(
        {
            "echo": _stdio_server(
                cwd="server-dir",
                env={"MCP_GREETING": "${MCP_GREETING}", "MCP_MISSING": "${MCP_MISSING_VAR}"},
            )
        }
    )
    manager = McpManager(config, workdir, warn=lambda _: None)
    try:
        manager.load_tools()
        assert manager.call_tool("echo", "get_env", {"name": "MCP_GREETING"}) == "你好 MCP"
        assert manager.call_tool("echo", "get_env", {"name": "MCP_MISSING"}) == ""
        assert manager.call_tool("echo", "current_dir", {}) == str(sub.resolve())
    finally:
        manager.close()


def test_stdio_env_drops_inherited_secret_names_but_keeps_explicit_env(
    workdir: Path, home_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MCP_PROBE_TOKEN", "inherited-token")
    monkeypatch.setenv("MCP_PROBE_PASSWORD", "inherited-password")
    monkeypatch.setenv("MCP_PROBE_PLAIN", "inherited-plain")
    monkeypatch.setenv("MCP_PROBE_API_KEY", "leaked-secret")
    config = _config(
        {
            "echo": _stdio_server(
                env={
                    "MCP_PROBE_TOKEN": "explicit-token",
                    "MCP_PROBE_PASSWORD": "${MCP_PROBE_PASSWORD}",
                }
            )
        }
    )
    manager = McpManager(config, workdir, warn=lambda _: None)
    try:
        manager.load_tools()

        def server_env(name: str) -> str:
            return manager.call_tool("echo", "get_env", {"name": name})

        assert server_env("MCP_PROBE_API_KEY") == ""
        assert server_env("MCP_PROBE_TOKEN") == "explicit-token"
        assert server_env("MCP_PROBE_PASSWORD") == "inherited-password"
        assert server_env("MCP_PROBE_PLAIN") == "inherited-plain"
        assert server_env("HOME") == str(home_dir)
        assert server_env("PATH")
    finally:
        manager.close()


def test_stdio_env_ignores_shell_env_passthrough(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MCP_PROBE_SECRET", "kept-secret")
    config = Config.model_validate(
        {
            "mcp": {"servers": {"echo": _stdio_server()}},
            "tools": {"shell_env_passthrough": ["MCP_PROBE_SECRET"]},
        }
    )
    manager = McpManager(config, workdir, warn=lambda _: None)
    try:
        manager.load_tools()
        assert manager.call_tool("echo", "get_env", {"name": "MCP_PROBE_SECRET"}) == ""
    finally:
        manager.close()


def test_stdio_env_passes_named_secret_only_through_explicit_server_env(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MCP_PROBE_SECRET", "explicit-secret")
    config = _config({"echo": _stdio_server(env={"MCP_PROBE_SECRET": "${MCP_PROBE_SECRET}"})})
    manager = McpManager(config, workdir, warn=lambda _: None)
    try:
        manager.load_tools()
        secret = manager.call_tool("echo", "get_env", {"name": "MCP_PROBE_SECRET"})
        assert secret == "explicit-secret"
    finally:
        manager.close()


def test_url_template_and_header_env_expansion(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: list[tuple[str, str, str]] = []

    class CaptureHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self._record()

        def do_POST(self) -> None:
            self._record()

        def _record(self) -> None:
            captured.append(
                (
                    self.path,
                    self.headers.get("Authorization", ""),
                    self.headers.get("X-Missing", ""),
                )
            )
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format: str, *args: Any) -> None:
            return None

    http_server = ThreadingHTTPServer(("127.0.0.1", 0), CaptureHandler)
    port = http_server.server_address[1]
    thread = threading.Thread(target=http_server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("MCP_TEST_TOKEN", "secret-token")
    config = _config(
        {
            "hindsight": {
                "transport": "streamable_http",
                "url": f"http://127.0.0.1:{port}/mcp/{{bank_id}}/",
                "headers": {
                    "Authorization": "Bearer ${MCP_TEST_TOKEN}",
                    "X-Missing": "${MCP_ABSENT_TOKEN}",
                },
                "timeout_s": 5.0,
            }
        }
    )
    warnings: list[str] = []
    manager = McpManager(config, workdir, warn=warnings.append)
    try:
        assert manager.load_tools() == []
    finally:
        manager.close()
        http_server.shutdown()
        http_server.server_close()
        thread.join(timeout=5.0)
    assert warnings
    expected_path = f"/mcp/{resolve_bank('auto', workdir)}/"
    assert captured
    assert all(path == expected_path for path, _auth, _missing in captured)
    assert all(auth == "Bearer secret-token" for _path, auth, _missing in captured)
    assert all(missing == "" for _path, _auth, missing in captured)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_port(port: int, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.1)
    raise AssertionError(f"HTTP MCP server 未在 {timeout} 秒内监听端口 {port}")


@pytest.fixture
def http_echo_server() -> Iterator[str]:
    port = _free_port()
    process = subprocess.Popen(
        [sys.executable, str(FIXTURE_SERVER), "--http", "--port", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        _wait_for_port(port)
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def test_streamable_http_transport_discovers_and_calls_tools(
    workdir: Path, http_echo_server: str
) -> None:
    config = _config(
        {
            "remote": {
                "transport": "streamable_http",
                "url": http_echo_server,
                "timeout_s": 10.0,
                "tool_risks": {"echo": "readonly"},
            }
        }
    )
    warnings: list[str] = []
    manager = McpManager(config, workdir, warn=warnings.append)
    try:
        specs = manager.load_tools()
        assert warnings == []
        names = {spec.meta.name for spec in specs}
        assert {"mcp__remote__echo", "mcp__remote__add"} <= names
        echo = next(spec for spec in specs if spec.original_name == "echo")
        assert echo.meta.risk is RiskLevel.READONLY
        assert echo.tool.invoke({"text": "HTTP 你好"}) == "HTTP 你好"
        statuses = manager.statuses()
        assert statuses[0].ok is True
        assert statuses[0].name == "remote"
    finally:
        manager.close()


def test_no_enabled_servers_and_close_is_idempotent(workdir: Path) -> None:
    config = _config({"disabled": _stdio_server(enabled=False)})
    warnings: list[str] = []
    manager = McpManager(config, workdir, warn=warnings.append)
    assert manager.load_tools() == []
    assert manager.statuses() == []
    assert warnings == []
    manager.close()
    manager.close()
    assert manager.load_tools() == []

    enabled_config = _config({"echo": _stdio_server()})
    running = McpManager(enabled_config, workdir, warn=lambda _: None)
    running.load_tools()
    running.close()
    running.close()
    result = json.loads(running.call_tool("echo", "echo", {"text": "after close"}))
    assert result["ok"] is False
