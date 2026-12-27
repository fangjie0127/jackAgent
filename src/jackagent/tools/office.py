from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, InjectedToolCallId, tool
from pydantic import BaseModel, Field
from pypdf import PdfReader

from jackagent.core.session import session_tmp_dir
from jackagent.security.env import filter_subprocess_env
from jackagent.security.paths import WorkspaceBoundary, WorkspaceBoundaryError

MIN_OFFICECLI_VERSION = (1, 0, 137)
MIN_OFFICECLI_VERSION_TEXT = "1.0.137"
OFFICECLI_TIMEOUT_S = 120
OFFICECLI_VERSION_TIMEOUT_S = 10
OFFICECLI_ENV = {
    "OFFICECLI_RESIDENT_FLUSH": "each",
    "OFFICECLI_SKIP_UPDATE": "1",
}
SUPPORTED_INPUT_SUFFIXES = frozenset({".docx", ".xlsx", ".pptx", ".pdf"})
OFFICE_WRITE_SUFFIXES = frozenset({".docx", ".xlsx", ".pptx"})
EDIT_SUBCOMMANDS = frozenset({"add", "set", "remove", "batch", "merge", "raw-set"})
OFFICE_VIEW_MODES = frozenset({"outline", "text", "annotated", "stats", "issues"})
PDF_VIEW_MODES = frozenset({"text", "stats"})
OFFICE_RENDER_FORMATS = frozenset({"html", "png"})
HEADLESS_BROWSER_NAMES = (
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "chrome",
    "msedge",
    "microsoft-edge",
    "brave-browser",
)
HEADLESS_BROWSER_PATHS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "~/Applications/Chromium.app/Contents/MacOS/Chromium",
    "~/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "~/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/microsoft-edge",
    "/usr/bin/brave-browser",
    "/snap/bin/chromium",
)
DEFAULT_SUGGESTION = "检查文件路径与格式，或调用 office_help 查看命令用法。"
PDF_READONLY_SUGGESTION = "PDF 仅支持通过 office_view 读取（mode=text 或 stats）"
OUTPUT_NAME_SUGGESTION = "output 只能是文件名，不能包含路径分隔符；渲染产物固定写入会话临时目录"
STDERR_SUMMARY_LIMIT = 2000
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_IEND_TAIL_SIZE = 12
_PARSE_FAILED = object()
_VERSION_PATTERN = re.compile(r"(\d+)\.(\d+)\.(\d+)")


@dataclass(frozen=True)
class OfficeCliInfo:
    path: str
    version: str | None
    supported: bool


@dataclass(frozen=True)
class OfficeSettings:
    boundary: WorkspaceBoundary
    session_id: str
    view_max_rows: int
    env_passthrough: tuple[str, ...]


class OfficeEditInput(BaseModel):
    command: str = Field(description="白名单子命令：add、set、remove、batch、merge、raw-set")
    args: list[str] = Field(
        default_factory=list,
        description="传给子命令的参数列表，args[0] 为文档路径；merge 时 args[1] 为输出路径",
    )


def parse_version(text: str) -> tuple[int, int, int] | None:
    match = _VERSION_PATTERN.search(text)
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def _officecli_path() -> str | None:
    return shutil.which("officecli")


def _run_process(
    args: list[str], timeout: int, env_passthrough: Collection[str]
) -> subprocess.CompletedProcess[str]:
    env = {**filter_subprocess_env(os.environ, env_passthrough), **OFFICECLI_ENV}
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env=env,
    )


def detect_headless_browser() -> str | None:
    for name in HEADLESS_BROWSER_NAMES:
        found = shutil.which(name)
        if found is not None:
            return found
    for raw in HEADLESS_BROWSER_PATHS:
        candidate = Path(raw).expanduser()
        if candidate.is_file():
            return str(candidate)
    return None


def detect_officecli(env_passthrough: Collection[str]) -> OfficeCliInfo | None:
    path = _officecli_path()
    if path is None:
        return None
    try:
        completed = _run_process([path, "--version"], OFFICECLI_VERSION_TIMEOUT_S, env_passthrough)
    except (OSError, subprocess.SubprocessError):
        return OfficeCliInfo(path=path, version=None, supported=False)
    parsed = (
        parse_version(f"{completed.stdout}{completed.stderr}")
        if completed.returncode == 0
        else None
    )
    if parsed is None:
        return OfficeCliInfo(path=path, version=None, supported=False)
    return OfficeCliInfo(
        path=path,
        version=".".join(str(part) for part in parsed),
        supported=parsed >= MIN_OFFICECLI_VERSION,
    )


def office_tools_available(env_passthrough: Collection[str]) -> bool:
    info = detect_officecli(env_passthrough)
    return info is not None and info.supported


def create_office_tools(settings: OfficeSettings) -> list[BaseTool]:
    @tool("office_view")
    def office_view(
        path: str,
        mode: str = "text",
        page: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> ToolMessage:
        """读取 docx/xlsx/pptx 文档或 PDF 的内容。

        mode 支持 outline、text、annotated、stats、issues；读取 PDF 时仅支持 text 与 stats。
        page 用于指定 PDF 页码或区间（如 "1" 或 "1-3"），从 1 开始计数。
        """
        call_id = tool_call_id or uuid.uuid4().hex
        result = _resolve_input(settings, path)
        if isinstance(result, dict):
            return _tool_message(result, "office_view", call_id)
        resolved = result
        if resolved.suffix.lower() == ".pdf":
            payload = _view_pdf(resolved, mode, page, settings.view_max_rows)
            return _tool_message(payload, "office_view", call_id)
        if mode not in OFFICE_VIEW_MODES:
            payload = _error_payload(
                "mode 参数无效",
                "invalid_value",
                f"mode 必须是 {'、'.join(sorted(OFFICE_VIEW_MODES))} 之一",
            )
            return _tool_message(payload, "office_view", call_id)
        args = ["view", str(resolved), mode]
        if page is not None:
            args.extend(["--page", str(page)])
        if mode in {"text", "annotated"}:
            args.extend(["--max-lines", str(settings.view_max_rows)])
        payload = _run_officecli(args, OFFICECLI_TIMEOUT_S, settings.env_passthrough)
        return _tool_message(payload, "office_view", call_id)

    @tool("office_query")
    def office_query(
        path: str,
        selector: str,
        depth: int | None = None,
        find: bool = False,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> ToolMessage:
        """按路径或选择器精确查询 docx/xlsx/pptx 文档。

        selector 以 "/" 开头时按文档路径读取（get），可用 depth 控制展开深度；
        其他选择器按节点查询（query），find=True 时只返回匹配位置。
        """
        call_id = tool_call_id or uuid.uuid4().hex
        result = _resolve_input(settings, path)
        if isinstance(result, dict):
            return _tool_message(result, "office_query", call_id)
        resolved = result
        pdf_error = _reject_pdf(resolved)
        if pdf_error is not None:
            return _tool_message(pdf_error, "office_query", call_id)
        if not isinstance(selector, str) or not selector.strip():
            payload = _error_payload("selector 参数无效", "invalid_value", "请传入非空的 selector")
            return _tool_message(payload, "office_query", call_id)
        normalized_selector = selector.strip()
        if depth is not None and depth <= 0:
            payload = _error_payload("depth 参数无效", "invalid_value", "depth 必须是正整数")
            return _tool_message(payload, "office_query", call_id)
        if normalized_selector.startswith("/"):
            args = ["get", str(resolved), normalized_selector]
            if depth is not None:
                args.extend(["--depth", str(depth)])
        else:
            args = ["query", str(resolved), normalized_selector]
            if find:
                args.append("--find")
        return _tool_message(
            _run_officecli(args, OFFICECLI_TIMEOUT_S, settings.env_passthrough),
            "office_query",
            call_id,
        )

    @tool("office_validate")
    def office_validate(
        path: str,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> ToolMessage:
        """校验 docx/xlsx/pptx 文档的结构与内容合法性。"""
        call_id = tool_call_id or uuid.uuid4().hex
        result = _resolve_input(settings, path)
        if isinstance(result, dict):
            return _tool_message(result, "office_validate", call_id)
        resolved = result
        pdf_error = _reject_pdf(resolved)
        if pdf_error is not None:
            return _tool_message(pdf_error, "office_validate", call_id)
        return _tool_message(
            _run_officecli(
                ["validate", str(resolved)], OFFICECLI_TIMEOUT_S, settings.env_passthrough
            ),
            "office_validate",
            call_id,
        )

    @tool("office_render")
    def office_render(
        path: str,
        format: str = "html",
        output: str | None = None,
        page: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> ToolMessage:
        """把 docx/xlsx/pptx 渲染为 HTML 或 PNG，产物写入会话临时目录的 render 子目录。

        format 支持 html 与 png；png 需要本机 headless 浏览器，缺失时降级为 html。
        output 只能是文件名，省略时使用源文件名；page 仅用于 png（如 "1" 或 "1-3"）。
        """
        call_id = tool_call_id or uuid.uuid4().hex
        result = _resolve_input(settings, path)
        if isinstance(result, dict):
            return _tool_message(result, "office_render", call_id)
        resolved = result
        pdf_error = _reject_pdf(resolved)
        if pdf_error is not None:
            return _tool_message(pdf_error, "office_render", call_id)
        if format not in OFFICE_RENDER_FORMATS:
            payload = _error_payload(
                "format 参数无效",
                "invalid_value",
                "当前支持 html 或 png 格式",
            )
            return _tool_message(payload, "office_render", call_id)
        page_text: str | None = None
        if page is not None:
            if not isinstance(page, str) or not page.strip():
                payload = _error_payload(
                    "page 参数无效",
                    "invalid_value",
                    'page 需为非空字符串，例如 "1" 或 "1-3"',
                )
                return _tool_message(payload, "office_render", call_id)
            page_text = page.strip()
        if format == "png" and detect_headless_browser() is not None:
            out_path = _render_target(settings, output, resolved.stem, "png")
            if isinstance(out_path, dict):
                return _tool_message(out_path, "office_render", call_id)
            args = ["view", str(resolved), "screenshot", "-o", str(out_path)]
            if page_text is not None:
                args.extend(["--page", page_text])
            out_path.unlink(missing_ok=True)
            payload = _render_artifact(out_path, args, settings.env_passthrough)
            # Why: officecli 的 Chrome teardown watchdog 会在写完完整 PNG 后异常退出并报
            # no_screenshot_backend，此时以真实产物为准，不看退出码
            if (
                payload.get("ok") is not True
                and payload.get("code") == "no_screenshot_backend"
                and _is_complete_png(out_path)
            ):
                accepted: dict[str, Any] = {
                    "ok": True,
                    "format": "png",
                    "output_path": str(out_path),
                    "warning": (
                        "officecli 的 Chrome teardown watchdog 异常退出（no_screenshot_backend），"
                        "但已生成完整 PNG 产物"
                    ),
                }
                if "data" in payload:
                    accepted["data"] = payload["data"]
                payload = accepted
            if payload.get("ok") is not True:
                return _tool_message(payload, "office_render", call_id)
            payload["format"] = "png"
            return _tool_message(payload, "office_render", call_id)
        out_path = _render_target(settings, output, resolved.stem, "html")
        if isinstance(out_path, dict):
            return _tool_message(out_path, "office_render", call_id)
        payload = _render_artifact(
            out_path,
            ["view", str(resolved), "html", "-o", str(out_path)],
            settings.env_passthrough,
        )
        if payload.get("ok") is not True:
            return _tool_message(payload, "office_render", call_id)
        payload["format"] = "html"
        if format == "png":
            payload["requested_format"] = "png"
            payload["degraded"] = True
            payload["suggestion"] = (
                "未检测到 headless 浏览器（Chrome/Chromium 等），PNG 渲染已降级为 HTML；"
                "请使用 HTML 产物，或改用 office_validate 与 office_view issues/stats 做结构检查"
            )
        return _tool_message(payload, "office_render", call_id)

    @tool("office_help")
    def office_help(
        format: str | None = None,
        type: str | None = None,
        verb: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> ToolMessage:
        """查询 OfficeCLI 的命令用法与参数说明。

        format 指定文档格式（如 docx、xlsx、pptx）；提供 verb 时需同时提供 format；
        提供 type 时需同时提供 verb。
        """
        call_id = tool_call_id or uuid.uuid4().hex
        normalized_format, format_error = _optional_text(format, "format")
        if format_error is not None:
            return _tool_message(format_error, "office_help", call_id)
        normalized_verb, verb_error = _optional_text(verb, "verb")
        if verb_error is not None:
            return _tool_message(verb_error, "office_help", call_id)
        normalized_type, type_error = _optional_text(type, "type")
        if type_error is not None:
            return _tool_message(type_error, "office_help", call_id)
        if normalized_verb is not None and normalized_format is None:
            payload = _error_payload(
                "verb 需要与 format 一起使用",
                "invalid_value",
                "同时提供 format 与 verb，或只传 format",
            )
            return _tool_message(payload, "office_help", call_id)
        if normalized_type is not None and normalized_verb is None:
            payload = _error_payload(
                "type 需要与 verb 一起使用",
                "invalid_value",
                "同时提供 verb 与 type，或省略 type",
            )
            return _tool_message(payload, "office_help", call_id)
        args = ["help"]
        if normalized_format is not None:
            args.append(normalized_format)
        if normalized_verb is not None:
            args.append(normalized_verb)
        if normalized_type is not None:
            args.append(normalized_type)
        return _tool_message(
            _run_officecli(args, OFFICECLI_TIMEOUT_S, settings.env_passthrough),
            "office_help",
            call_id,
        )

    @tool("office_create")
    def office_create(
        path: str,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> ToolMessage:
        """在工作区内创建空白 docx/xlsx/pptx 文档，类型由扩展名决定。"""
        call_id = tool_call_id or uuid.uuid4().hex
        result = _resolve_office_path(settings, path)
        if isinstance(result, dict):
            return _tool_message(result, "office_create", call_id)
        resolved = result
        try:
            resolved.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            payload = _error_payload(
                "无法创建目标目录",
                "create_failed",
                "确认目标目录位于工作区内且可写",
                reason=_short_exception(exc),
            )
            return _tool_message(payload, "office_create", call_id)
        payload = _run_officecli(
            ["create", str(resolved)], OFFICECLI_TIMEOUT_S, settings.env_passthrough
        )
        if payload.get("ok") is True:
            payload["path"] = str(resolved)
        return _tool_message(payload, "office_create", call_id)

    @tool("office_edit", args_schema=OfficeEditInput)
    def office_edit(
        command: str,
        args: list[str],
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> ToolMessage:
        """按白名单子命令编辑 docx/xlsx/pptx 文档。

        允许的子命令：add、set、remove、batch、merge、raw-set。
        args 为传给子命令的参数列表，args[0] 必须是文档路径；
        merge 时 args[0] 为模板路径、args[1] 为输出路径。
        复杂属性先调用 office_help 查询用法。
        """
        call_id = tool_call_id or uuid.uuid4().hex
        if not isinstance(command, str) or command not in EDIT_SUBCOMMANDS:
            allowed = "、".join(sorted(EDIT_SUBCOMMANDS))
            payload = _error_payload(
                f"不允许的子命令：{command}",
                "command_not_allowed",
                f"office_edit 仅支持以下子命令：{allowed}",
            )
            return _tool_message(payload, "office_edit", call_id)
        if (
            not isinstance(args, list)
            or not args
            or not all(isinstance(arg, str) and arg.strip() for arg in args)
        ):
            payload = _error_payload(
                "args 参数无效",
                "invalid_value",
                "args 必须是非空字符串数组，args[0] 为文档路径",
            )
            return _tool_message(payload, "office_edit", call_id)
        normalized_args = list(args)
        if command == "merge":
            if len(normalized_args) < 2:
                payload = _error_payload(
                    "args 参数无效",
                    "invalid_value",
                    "merge 需要 args[0] 为模板文档路径、args[1] 为输出文档路径",
                )
                return _tool_message(payload, "office_edit", call_id)
            template = _resolve_office_path(settings, normalized_args[0], readable=True)
            if isinstance(template, dict):
                return _tool_message(template, "office_edit", call_id)
            output = _resolve_office_path(settings, normalized_args[1])
            if isinstance(output, dict):
                return _tool_message(output, "office_edit", call_id)
            normalized_args[0] = str(template)
            normalized_args[1] = str(output)
        else:
            document = _resolve_office_path(settings, normalized_args[0])
            if isinstance(document, dict):
                return _tool_message(document, "office_edit", call_id)
            normalized_args[0] = str(document)
        payload = _run_officecli(
            [command, *normalized_args], OFFICECLI_TIMEOUT_S, settings.env_passthrough
        )
        return _tool_message(payload, "office_edit", call_id)

    return [
        office_view,
        office_query,
        office_validate,
        office_render,
        office_help,
        office_create,
        office_edit,
    ]


def _run_officecli(
    args: Sequence[str], timeout_s: int, env_passthrough: Collection[str]
) -> dict[str, Any]:
    try:
        completed = _run_process(["officecli", *args, "--json"], timeout_s, env_passthrough)
    except subprocess.TimeoutExpired:
        return _error_payload(
            "officecli 执行超时",
            "timeout",
            "检查文件是否过大或损坏，或缩小查询范围",
        )
    except OSError:
        return _error_payload(
            "officecli 不可用",
            "officecli_missing",
            "请安装 officecli 并确认其在 PATH 中",
        )
    stdout = completed.stdout or ""
    stderr = completed.stderr or ""
    parsed = _parse_json_value(stdout)
    if parsed is _PARSE_FAILED:
        return _plain_output_result(completed.returncode, stdout, stderr)
    if isinstance(parsed, dict):
        ok = parsed["success"] is True if "success" in parsed else completed.returncode == 0
        if ok:
            return {"ok": True, "data": parsed}
        return _envelope_error(parsed, completed.returncode, stderr)
    if completed.returncode == 0:
        return {"ok": True, "data": parsed}
    return _plain_output_result(completed.returncode, stdout, stderr)


def _plain_output_result(returncode: int, stdout: str, stderr: str) -> dict[str, Any]:
    if returncode == 0:
        return {"ok": True, "data": {"output": stdout}}
    payload = _error_payload(
        "officecli 调用失败",
        "officecli_failed",
        DEFAULT_SUGGESTION,
        exit_code=returncode,
    )
    summary = _tail(stderr) or _tail(stdout)
    if summary:
        payload["stderr_summary"] = summary
    return payload


def _envelope_error(
    parsed: Mapping[str, Any],
    returncode: int,
    stderr: str,
) -> dict[str, Any]:
    raw_error = parsed.get("error")
    message = "officecli 调用失败"
    code: str | None = None
    suggestion = DEFAULT_SUGGESTION
    if isinstance(raw_error, Mapping):
        inner = raw_error.get("error")
        if isinstance(inner, str) and inner:
            message = inner
        raw_code = raw_error.get("code")
        if isinstance(raw_code, str) and raw_code:
            code = raw_code
        raw_suggestion = raw_error.get("suggestion")
        if isinstance(raw_suggestion, str) and raw_suggestion:
            suggestion = raw_suggestion
    elif isinstance(raw_error, str) and raw_error:
        message = raw_error
    if code is None:
        top_level_code = parsed.get("code")
        if isinstance(top_level_code, str) and top_level_code:
            code = top_level_code
    payload: dict[str, Any] = {
        "ok": False,
        "error": message,
        "suggestion": suggestion,
        "exit_code": returncode,
    }
    if code is not None:
        payload["code"] = code
    summary = _tail(stderr)
    if summary:
        payload["stderr_summary"] = summary
    warnings = parsed.get("warnings")
    if isinstance(warnings, str):
        if warnings.strip():
            payload["warnings"] = warnings
    elif isinstance(warnings, list | tuple | dict) and warnings:
        payload["warnings"] = warnings
    return payload


def _parse_json_value(text: str) -> object:
    try:
        parsed: object = json.loads(text)
    except ValueError:
        return _PARSE_FAILED
    return parsed


def _tail(text: str) -> str:
    stripped = text.strip()
    if len(stripped) <= STDERR_SUMMARY_LIMIT:
        return stripped
    return stripped[-STDERR_SUMMARY_LIMIT:]


def _resolve_input(settings: OfficeSettings, raw: str) -> Path | dict[str, Any]:
    if not isinstance(raw, str) or not raw.strip():
        return _error_payload("路径参数无效", "invalid_value", "请传入工作区内的非空文件路径")
    try:
        resolved = settings.boundary.resolve_readable(raw)
    except WorkspaceBoundaryError as exc:
        return _error_payload(
            "工具调用被拒绝",
            "path_outside_workspace",
            "只能读取工作区允许目录内的文件",
            reason=str(exc),
            allowed_dirs=list(settings.boundary.allowed_dirs),
        )
    if not resolved.is_file():
        return _error_payload("文件不存在", "file_not_found", f"确认文件路径是否存在：{raw}")
    if resolved.suffix.lower() not in SUPPORTED_INPUT_SUFFIXES:
        return _error_payload(
            "不支持的文件类型",
            "unsupported_type",
            "支持 docx、xlsx、pptx 与 pdf 文件",
        )
    return resolved


def _resolve_office_path(
    settings: OfficeSettings,
    raw: object,
    *,
    readable: bool = False,
) -> Path | dict[str, Any]:
    if not isinstance(raw, str) or not raw.strip():
        return _error_payload("路径参数无效", "invalid_value", "请传入工作区内的非空文件路径")
    resolver = settings.boundary.resolve_readable if readable else settings.boundary.resolve
    try:
        resolved = resolver(raw)
    except WorkspaceBoundaryError as exc:
        suggestion = (
            "只能读取工作区允许目录内的文件" if readable else "只能写入工作区允许目录内的文件"
        )
        return _error_payload(
            "工具调用被拒绝",
            "path_outside_workspace",
            suggestion,
            reason=str(exc),
            allowed_dirs=list(settings.boundary.allowed_dirs),
        )
    if resolved.suffix.lower() not in OFFICE_WRITE_SUFFIXES:
        return _error_payload(
            "不支持的文件类型",
            "unsupported_type",
            "支持 docx、xlsx、pptx 文件",
        )
    return resolved


def _render_target(
    settings: OfficeSettings,
    output: str | None,
    stem: str,
    extension: str,
) -> Path | dict[str, Any]:
    filename = _render_filename(output, stem, extension)
    if isinstance(filename, dict):
        return filename
    render_dir = (session_tmp_dir(settings.session_id) / "render").resolve()
    out_path = (render_dir / filename).resolve()
    if not out_path.is_relative_to(render_dir):
        return _error_payload("output 参数无效", "invalid_value", OUTPUT_NAME_SUGGESTION)
    return out_path


def _render_artifact(
    out_path: Path, args: list[str], env_passthrough: Collection[str]
) -> dict[str, Any]:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = _run_officecli(args, OFFICECLI_TIMEOUT_S, env_passthrough)
    if payload.get("ok") is not True:
        return payload
    if not out_path.is_file():
        return _error_payload(
            "渲染产物未生成",
            "render_failed",
            "检查文件是否有效，或使用 office_validate 与 office_view issues 排查",
        )
    payload["output_path"] = str(out_path)
    return payload


def _is_complete_png(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        size = path.stat().st_size
        if size < len(PNG_SIGNATURE) + PNG_IEND_TAIL_SIZE:
            return False
        with path.open("rb") as handle:
            head = handle.read(len(PNG_SIGNATURE))
            handle.seek(size - PNG_IEND_TAIL_SIZE)
            tail = handle.read(PNG_IEND_TAIL_SIZE)
    except OSError:
        return False
    return head == PNG_SIGNATURE and tail[4:8] == b"IEND"


def _reject_pdf(resolved: Path) -> dict[str, Any] | None:
    if resolved.suffix.lower() == ".pdf":
        return _error_payload("不支持的文件类型", "unsupported_type", PDF_READONLY_SUGGESTION)
    return None


def _view_pdf(path: Path, mode: str, page: str | None, max_rows: int) -> dict[str, Any]:
    if mode not in PDF_VIEW_MODES:
        return _error_payload("mode 参数无效", "invalid_value", "PDF 支持 text 或 stats 模式")
    try:
        reader = PdfReader(str(path))
        page_count = len(reader.pages)
    except Exception as exc:
        return _error_payload(
            "无法读取 PDF",
            "invalid_pdf",
            "确认文件是有效的 PDF 文件",
            reason=_short_exception(exc),
        )
    if page_count == 0:
        return _error_payload("PDF 没有页面", "invalid_value", "确认文件是有效的 PDF 文件")
    if mode == "stats":
        raw_metadata = reader.metadata
        metadata: dict[str, str] = {}
        if raw_metadata is not None:
            metadata = {str(key): str(value) for key, value in raw_metadata.items()}
        return {"ok": True, "data": {"page_count": page_count, "metadata": metadata}}
    selection = _parse_page_selection(page, page_count)
    if selection is None:
        return _error_payload(
            "page 参数无效",
            "invalid_value",
            f'page 取值范围为 1-{page_count}，例如 "1" 或 "1-{page_count}"',
        )
    start, end = selection
    pages: list[dict[str, Any]] = []
    for index in range(start, end + 1):
        try:
            raw_text = reader.pages[index - 1].extract_text() or ""
        except Exception as exc:
            return _error_payload(
                "无法读取 PDF",
                "invalid_pdf",
                "确认文件是有效的 PDF 文件",
                reason=_short_exception(exc),
            )
        text, truncated = _truncate_lines(raw_text, max_rows)
        pages.append({"page": index, "text": text, "truncated": truncated})
    return {"ok": True, "data": {"page_count": page_count, "pages": pages}}


def _parse_page_selection(raw: str | None, page_count: int) -> tuple[int, int] | None:
    if raw is None:
        return 1, page_count
    text = raw.strip()
    if not text:
        return None
    if "-" in text:
        start_text, _, end_text = text.partition("-")
        if not start_text.isdigit() or not end_text.isdigit():
            return None
        start = int(start_text)
        end = int(end_text)
    else:
        if not text.isdigit():
            return None
        start = end = int(text)
    if start < 1 or end < start or end > page_count:
        return None
    return start, end


def _truncate_lines(text: str, max_rows: int) -> tuple[str, bool]:
    lines = text.splitlines()
    if len(lines) <= max_rows:
        return text, False
    kept = "\n".join(lines[:max_rows])
    marker = f"\n...（本页超过 {max_rows} 行，已截断）..."
    return f"{kept}{marker}", True


def _short_exception(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"[:200]


def _render_filename(output: str | None, stem: str, extension: str) -> str | dict[str, Any]:
    if output is None:
        return f"{stem}.{extension}"
    invalid = _error_payload("output 参数无效", "invalid_value", OUTPUT_NAME_SUGGESTION)
    if not isinstance(output, str) or not output.strip():
        return invalid
    name = output.strip()
    if name in {".", ".."} or "/" in name or "\\" in name or "\x00" in name:
        return invalid
    suffix = f".{extension}"
    lower = name.lower()
    if lower.endswith(suffix):
        return name
    for known in ("html", "png"):
        known_suffix = f".{known}"
        if lower.endswith(known_suffix):
            return f"{name[: -len(known_suffix)]}{suffix}"
    return f"{name}{suffix}"


def _optional_text(value: str | None, name: str) -> tuple[str | None, dict[str, Any] | None]:
    if value is None:
        return None, None
    if not isinstance(value, str) or not value.strip():
        return None, _error_payload(
            f"{name} 参数无效",
            "invalid_value",
            f"{name} 不能为空字符串",
        )
    return value.strip(), None


def _tool_message(payload: dict[str, Any], tool_name: str, call_id: str) -> ToolMessage:
    return ToolMessage(
        content=json.dumps(payload, ensure_ascii=False),
        name=tool_name,
        tool_call_id=call_id,
        status="success" if payload.get("ok") is True else "error",
    )


def _error_payload(
    error: str,
    code: str,
    suggestion: str,
    **extra: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "ok": False,
        "error": error,
        "code": code,
        "suggestion": suggestion,
    }
    payload.update(extra)
    return payload
