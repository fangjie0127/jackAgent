from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import time
import uuid
from dataclasses import dataclass
from typing import Annotated

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, InjectedToolCallId, tool

from jackagent.core.session import save_session_output
from jackagent.core.truncation import truncate_text
from jackagent.security.env import filter_subprocess_env
from jackagent.security.paths import WorkspaceBoundary, WorkspaceBoundaryError


@dataclass(frozen=True)
class ShellSettings:
    boundary: WorkspaceBoundary
    session_id: str
    timeout_s: int
    max_output_chars: int
    env_passthrough: tuple[str, ...]


def create_run_shell_tool(settings: ShellSettings) -> BaseTool:
    @tool("run_shell")
    def run_shell(
        command: str,
        cwd: str | None = None,
        timeout: int | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> ToolMessage:
        """在工作区执行 shell 命令，返回结构化 JSON 结果。

        cwd 只能位于工作区允许的目录内，省略时使用工作区根目录；越界会被拒绝。
        timeout 为超时秒数，省略时使用配置默认值，超时后终止整个进程组。
        输出超过上限时按头部 60% + 尾部 40% 截断并标注省略字符数；
        完整输出保存在 full_output_path 指向的文件中，可用 read_file 按需读取。
        """
        call_id = tool_call_id or uuid.uuid4().hex
        effective_timeout = settings.timeout_s if timeout is None else timeout
        if effective_timeout <= 0:
            return _error(
                "timeout 参数无效",
                reason=f"timeout 必须是正整数秒，当前为 {effective_timeout}",
                call_id=call_id,
            )
        try:
            resolved_cwd = settings.boundary.resolve_cwd(cwd)
        except WorkspaceBoundaryError as exc:
            return _error(
                "工具调用被拒绝",
                reason=str(exc),
                call_id=call_id,
                allowed_dirs=settings.boundary.allowed_dirs,
            )
        if not resolved_cwd.is_dir():
            return _error(
                "cwd 无效",
                reason=f"cwd 不是目录：{resolved_cwd}",
                call_id=call_id,
            )
        started = time.monotonic()
        env = filter_subprocess_env(os.environ, settings.env_passthrough)
        # Why: shell 会沿用继承来的 PWD（只要它指向同一目录），固定成解析后的路径，
        # 让 `cd ..` 这类逻辑路径与审批按 resolved_cwd 跟踪的结果一致。
        env["PWD"] = str(resolved_cwd)
        process = subprocess.Popen(
            command,
            shell=True,
            cwd=resolved_cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        )
        timed_out = False
        try:
            output, _ = process.communicate(timeout=effective_timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_process_group(process)
            output, _ = process.communicate()
        duration_ms = int((time.monotonic() - started) * 1000)
        raw_output = output or ""
        full_path = save_session_output(settings.session_id, call_id, raw_output)
        truncated = truncate_text(raw_output, settings.max_output_chars)
        exit_code = None if timed_out else process.returncode
        payload: dict[str, object] = {
            "ok": not timed_out and exit_code == 0,
            "command": command,
            "cwd": str(resolved_cwd),
            "exit_code": exit_code,
            "timed_out": timed_out,
            "duration_ms": duration_ms,
            "output": truncated.text,
            "truncated": truncated.truncated,
            "omitted_chars": truncated.omitted_chars,
            "original_chars": truncated.original_chars,
            "full_output_path": str(full_path),
        }
        if timed_out:
            payload["error"] = f"命令执行超时（{effective_timeout} 秒），已终止进程"
        return _result(payload, call_id)

    return run_shell


def _kill_process_group(process: subprocess.Popen[str]) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)


def _result(payload: dict[str, object], call_id: str) -> ToolMessage:
    return ToolMessage(
        content=json.dumps(payload, ensure_ascii=False),
        name="run_shell",
        tool_call_id=call_id,
        status="success" if payload.get("ok") is True else "error",
    )


def _error(
    message: str,
    *,
    reason: str,
    call_id: str,
    allowed_dirs: tuple[str, ...] | None = None,
) -> ToolMessage:
    payload: dict[str, object] = {"ok": False, "error": message, "reason": reason}
    if allowed_dirs is not None:
        payload["allowed_dirs"] = list(allowed_dirs)
    return _result(payload, call_id)
