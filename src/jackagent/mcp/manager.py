from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sys
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from langchain_core.tools import BaseTool, StructuredTool
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client

from jackagent.config import Config, McpServerConfig
from jackagent.core.memory import resolve_bank_with_source
from jackagent.security.env import filter_subprocess_env
from jackagent.tools.registry import RiskLevel, ToolMeta

_ENV_VAR_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_TOOL_NAME_UNSAFE_PATTERN = re.compile(r"[^A-Za-z0-9_-]")
_MAX_TOOL_NAME_LEN = 64
_TOOL_NAME_HASH_LEN = 8
_CONNECT_GRACE_S = 5.0
_CALL_GRACE_S = 5.0
_SHUTDOWN_TIMEOUT_S = 5.0
_THREAD_JOIN_TIMEOUT_S = 5.0
_LOOP_READY_TIMEOUT_S = 5.0


@dataclass(frozen=True)
class McpToolSpec:
    meta: ToolMeta
    server: str
    original_name: str
    tool: BaseTool


@dataclass(frozen=True)
class McpServerStatus:
    name: str
    ok: bool
    detail: str
    tools: tuple[str, ...]


class McpToolsProvider(Protocol):
    def load_tools(self) -> list[McpToolSpec]: ...

    def close(self) -> None: ...


class McpManager:
    def __init__(
        self,
        config: Config,
        workspace: Path,
        *,
        warn: Callable[[str], None] | None = None,
        timeout_cap: float | None = None,
    ) -> None:
        self._config = config
        self._workspace = workspace.resolve()
        self._warn = _stderr_warn if warn is None else warn
        self._timeout_cap = timeout_cap
        self._enabled = [
            (name, server) for name, server in config.mcp.servers.items() if server.enabled
        ]
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_ready = threading.Event()
        self._sessions: dict[str, ClientSession] = {}
        self._discovered: dict[str, list[Any]] = {}
        self._stop_events: dict[str, asyncio.Event] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._timeouts: dict[str, float] = {}
        self._specs: list[McpToolSpec] = []
        self._statuses: list[McpServerStatus] = []
        self._loaded = False
        self._closed = False

    def load_tools(self) -> list[McpToolSpec]:
        if self._loaded:
            return list(self._specs)
        self._loaded = True
        if not self._enabled:
            return []
        self._start_thread()
        self._connect_all_servers()
        self._build_specs()
        return list(self._specs)

    def call_tool(self, server: str, original_name: str, args: dict[str, Any]) -> str:
        loop = self._loop
        session = self._sessions.get(server)
        if self._closed or loop is None or session is None:
            return _error_json(f"MCP server {server} 不可用")
        timeout = self._timeouts.get(server, _CONNECT_GRACE_S)
        try:
            future = asyncio.run_coroutine_threadsafe(
                session.call_tool(original_name, args, read_timeout_seconds=timeout),
                loop,
            )
            result = future.result(timeout=timeout + _CALL_GRACE_S)
        except Exception as exc:
            return _error_json(_error_text(exc, timeout=timeout))
        return _format_result(result)

    def statuses(self) -> list[McpServerStatus]:
        return list(self._statuses)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        loop = self._loop
        thread = self._thread
        if loop is not None and loop.is_running():
            with suppress(Exception):
                future = asyncio.run_coroutine_threadsafe(self._shutdown(), loop)
                future.result(timeout=_SHUTDOWN_TIMEOUT_S + _CALL_GRACE_S)
            with suppress(Exception):
                loop.call_soon_threadsafe(loop.stop)
        if thread is not None and thread.is_alive():
            thread.join(timeout=_THREAD_JOIN_TIMEOUT_S)
        self._sessions.clear()
        self._discovered.clear()
        self._stop_events.clear()

    def _server_timeout(self, server: McpServerConfig) -> float:
        if self._timeout_cap is None:
            return server.timeout_s
        return min(server.timeout_s, self._timeout_cap)

    def _start_thread(self) -> None:
        self._thread = threading.Thread(target=self._thread_main, name="jackagent-mcp", daemon=True)
        self._thread.start()
        self._loop_ready.wait(timeout=_LOOP_READY_TIMEOUT_S)

    def _thread_main(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._loop_ready.set()
        try:
            loop.run_forever()
        finally:
            pending = [task for task in asyncio.all_tasks(loop) if not task.done()]
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.close()

    def _connect_all_servers(self) -> None:
        loop = self._loop
        if loop is None:
            return
        future = asyncio.run_coroutine_threadsafe(self._connect_all(), loop)
        future.result()

    async def _connect_all(self) -> None:
        loop = asyncio.get_running_loop()
        ready_futures: dict[str, asyncio.Future[None]] = {}
        tasks: dict[str, asyncio.Task[None]] = {}
        for name, server in self._enabled:
            timeout = self._server_timeout(server)
            self._timeouts[name] = timeout
            ready = loop.create_future()
            tasks[name] = asyncio.create_task(
                self._serve_server(name, server, timeout, ready),
                name=f"mcp-{name}",
            )
            ready_futures[name] = ready
        self._tasks = tasks
        results = await asyncio.gather(
            *(
                self._await_server(name, ready_futures[name], tasks[name])
                for name, _server in self._enabled
            )
        )
        self._statuses = list(results)

    async def _await_server(
        self,
        name: str,
        ready: asyncio.Future[None],
        task: asyncio.Task[None],
    ) -> McpServerStatus:
        timeout = self._timeouts.get(name, _CONNECT_GRACE_S)
        try:
            await asyncio.wait_for(asyncio.shield(ready), timeout=timeout + _CONNECT_GRACE_S)
        except Exception as exc:
            task.cancel()
            with suppress(BaseException):
                await task
            detail = _error_text(exc, timeout=timeout)
            self._warn(f"MCP server {name} 不可用：{detail}。已跳过该 server，其余能力不受影响。")
            return McpServerStatus(name=name, ok=False, detail=detail, tools=())
        discovered = self._discovered.get(name, [])
        prefixed = tuple(_tool_name(name, _tool_original_name(tool)) for tool in discovered)
        return McpServerStatus(name=name, ok=True, detail="已连接", tools=prefixed)

    async def _serve_server(
        self,
        name: str,
        server: McpServerConfig,
        timeout: float,
        ready: asyncio.Future[None],
    ) -> None:
        stack = AsyncExitStack()
        try:
            async with asyncio.timeout(timeout):
                streams = await stack.enter_async_context(self._transport(server))
                session = await stack.enter_async_context(ClientSession(*streams))
                await session.initialize()
                listed = await session.list_tools()
        except BaseException as exc:
            with suppress(BaseException):
                await stack.aclose()
            if not ready.done():
                ready.set_exception(
                    exc if isinstance(exc, Exception) else RuntimeError("MCP server 已取消")
                )
            if isinstance(exc, asyncio.CancelledError):
                return
            if not isinstance(exc, Exception):
                raise
            return
        self._sessions[name] = session
        self._discovered[name] = list(listed.tools)
        stop = asyncio.Event()
        self._stop_events[name] = stop
        ready.set_result(None)
        try:
            await stop.wait()
        except asyncio.CancelledError:
            pass
        finally:
            with suppress(BaseException):
                await stack.aclose()

    @asynccontextmanager
    async def _transport(self, server: McpServerConfig) -> AsyncIterator[tuple[Any, Any]]:
        if server.transport == "stdio":
            params = StdioServerParameters(
                command=server.command,
                args=list(server.args),
                env=self._stdio_env(server),
                cwd=self._stdio_cwd(server),
            )
            async with stdio_client(params) as streams:
                yield streams
            return
        headers = {key: _expand_env(value) for key, value in server.headers.items()}
        client = create_mcp_http_client(headers=headers or None, timeout=None)
        async with (
            client,
            streamable_http_client(
                self._resolve_url(server.url),
                http_client=client,
            ) as streams,
        ):
            yield streams

    def _resolve_url(self, url: str) -> str:
        bank = resolve_bank_with_source(self._config.memory, self._workspace).bank_id
        return url.replace("{bank_id}", bank)

    def _stdio_env(self, server: McpServerConfig) -> dict[str, str]:
        # 放行名单只作用于 run_shell：server 需要的变量在它自己的 env 里显式写出。
        env = filter_subprocess_env(os.environ, ())
        for key, value in server.env.items():
            env[key] = _expand_env(value)
        return env

    def _stdio_cwd(self, server: McpServerConfig) -> str | None:
        if not server.cwd:
            return None
        path = Path(server.cwd).expanduser()
        if not path.is_absolute():
            path = self._workspace / path
        return str(path)

    def _build_specs(self) -> None:
        seen: set[str] = set()
        specs: list[McpToolSpec] = []
        for name, server in self._enabled:
            for tool in self._discovered.get(name, []):
                original_name = _tool_original_name(tool)
                tool_name = _tool_name(name, original_name)
                if tool_name in seen:
                    self._warn(f"MCP 工具 {tool_name} 名称重复（server {name}），已跳过。")
                    continue
                seen.add(tool_name)
                specs.append(self._build_spec(name, server, tool, original_name, tool_name))
        self._specs = specs

    def _build_spec(
        self,
        server_name: str,
        server: McpServerConfig,
        tool: Any,
        original_name: str,
        tool_name: str,
    ) -> McpToolSpec:
        description = _tool_description(tool, server_name)
        risk = RiskLevel(server.tool_risks.get(original_name, server.risk))
        meta = ToolMeta(name=tool_name, group="mcp", risk=risk, description=description)

        def call(**kwargs: Any) -> str:
            return self.call_tool(server_name, original_name, kwargs)

        schema = tool.input_schema if isinstance(tool.input_schema, dict) else None
        wrapped = StructuredTool.from_function(
            func=call,
            name=tool_name,
            description=description,
            args_schema=schema,
        )
        return McpToolSpec(
            meta=meta,
            server=server_name,
            original_name=original_name,
            tool=wrapped,
        )

    async def _shutdown(self) -> None:
        for stop in self._stop_events.values():
            stop.set()
        tasks = [task for task in self._tasks.values() if not task.done()]
        if not tasks:
            return
        done, pending = await asyncio.wait(tasks, timeout=_SHUTDOWN_TIMEOUT_S)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            with suppress(BaseException):
                task.result()


def _stderr_warn(message: str) -> None:
    sys.stderr.write(f"警告：{message}\n")
    sys.stderr.flush()


def _tool_original_name(tool: Any) -> str:
    name = getattr(tool, "name", "")
    return name if isinstance(name, str) else str(name)


def _tool_description(tool: Any, server_name: str) -> str:
    raw = getattr(tool, "description", None)
    description = raw.strip() if isinstance(raw, str) else ""
    if description:
        return description
    return f"MCP 工具 {_tool_original_name(tool)}（server: {server_name}）"


def _sanitize(value: str) -> str:
    return _TOOL_NAME_UNSAFE_PATTERN.sub("_", value)


def _tool_name(server_name: str, original_name: str) -> str:
    full = f"mcp__{_sanitize(server_name)}__{_sanitize(original_name)}"
    if len(full) <= _MAX_TOOL_NAME_LEN:
        return full
    digest = hashlib.sha1(full.encode("utf-8")).hexdigest()[:_TOOL_NAME_HASH_LEN]
    prefix_len = _MAX_TOOL_NAME_LEN - _TOOL_NAME_HASH_LEN - 1
    return f"{full[:prefix_len]}_{digest}"


def _expand_env(value: str) -> str:
    return _ENV_VAR_PATTERN.sub(lambda match: os.environ.get(match.group(1), ""), value)


def _error_json(error: str) -> str:
    return json.dumps({"ok": False, "error": error}, ensure_ascii=False)


def _error_text(exc: BaseException, *, timeout: float | None = None) -> str:
    if isinstance(exc, TimeoutError):
        if timeout is not None:
            return f"超时（{timeout:g} 秒）"
        return "超时"
    text = " ".join(str(exc).split())
    return text or type(exc).__name__


def _format_result(result: Any) -> str:
    content = getattr(result, "content", None)
    if isinstance(content, list) and content:
        parts = [_format_block(block) for block in content]
        text = "\n".join(part for part in parts if part)
    else:
        structured = getattr(result, "structured_content", None)
        text = json.dumps(structured, ensure_ascii=False) if structured is not None else ""
    if getattr(result, "is_error", False):
        return _error_json(text or "MCP 工具返回错误")
    return text


def _format_block(block: Any) -> str:
    kind = getattr(block, "type", None)
    if kind == "text":
        text = getattr(block, "text", "")
        return text if isinstance(text, str) else ""
    if kind == "image":
        return f"[image: {getattr(block, 'mime_type', '')}]"
    if kind == "audio":
        return f"[audio: {getattr(block, 'mime_type', '')}]"
    if kind == "resource":
        resource = getattr(block, "resource", None)
        resource_text = getattr(resource, "text", None)
        if isinstance(resource_text, str):
            return resource_text
        return f"[resource: {getattr(resource, 'uri', '')}]"
    if kind == "resource_link":
        return f"[resource link: {getattr(block, 'uri', '')}]"
    return f"[{kind or 'unknown'}]"
