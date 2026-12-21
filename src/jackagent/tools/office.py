from __future__ import annotations

import json
import re
import shutil
import subprocess
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, InjectedToolCallId, tool
from pypdf import PdfReader

from jackagent.core.session import session_tmp_dir
from jackagent.security.paths import WorkspaceBoundary, WorkspaceBoundaryError

MIN_OFFICECLI_VERSION = (1, 0, 137)
MIN_OFFICECLI_VERSION_TEXT = "1.0.137"
OFFICECLI_TIMEOUT_S = 120
OFFICECLI_VERSION_TIMEOUT_S = 10
SUPPORTED_INPUT_SUFFIXES = frozenset({".docx", ".xlsx", ".pptx", ".pdf"})
OFFICE_VIEW_MODES = frozenset({"outline", "text", "annotated", "stats", "issues"})
PDF_VIEW_MODES = frozenset({"text", "stats"})
OFFICE_RENDER_FORMATS = frozenset({"html"})
DEFAULT_SUGGESTION = "检查文件路径与格式，或调用 office_help 查看命令用法。"
PDF_READONLY_SUGGESTION = "PDF 仅支持通过 office_view 读取（mode=text 或 stats）"
OUTPUT_NAME_SUGGESTION = "output 只能是文件名，不能包含路径分隔符；渲染产物固定写入会话临时目录"
STDERR_SUMMARY_LIMIT = 2000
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


def parse_version(text: str) -> tuple[int, int, int] | None:
    match = _VERSION_PATTERN.search(text)
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def _officecli_path() -> str | None:
    return shutil.which("officecli")


def _run_process(args: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def detect_officecli() -> OfficeCliInfo | None:
    path = _officecli_path()
    if path is None:
        return None
    try:
        completed = _run_process([path, "--version"], OFFICECLI_VERSION_TIMEOUT_S)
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


def office_tools_available() -> bool:
    info = detect_officecli()
    return info is not None and info.supported


def create_office_tools(settings: OfficeSettings) -> list[BaseTool]:
    @tool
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
        return _tool_message(_run_officecli(args, OFFICECLI_TIMEOUT_S), "office_view", call_id)

    @tool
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
            _run_officecli(args, OFFICECLI_TIMEOUT_S),
            "office_query",
            call_id,
        )

    @tool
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
            _run_officecli(["validate", str(resolved)], OFFICECLI_TIMEOUT_S),
            "office_validate",
            call_id,
        )

    @tool
    def office_render(
        path: str,
        format: str = "html",
        output: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> ToolMessage:
        """把 docx/xlsx/pptx 渲染为 HTML，产物写入会话临时目录的 render 子目录。

        format 当前仅支持 html；output 只能是文件名，省略时使用源文件名加 .html。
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
            payload = _error_payload("format 参数无效", "invalid_value", "当前仅支持 html 格式")
            return _tool_message(payload, "office_render", call_id)
        filename = _render_filename(output, resolved.stem)
        if isinstance(filename, dict):
            return _tool_message(filename, "office_render", call_id)
        render_dir = session_tmp_dir(settings.session_id) / "render"
        out_path = (render_dir / filename).resolve()
        if not out_path.is_relative_to(render_dir.resolve()):
            payload = _error_payload("output 参数无效", "invalid_value", OUTPUT_NAME_SUGGESTION)
            return _tool_message(payload, "office_render", call_id)
        render_dir.mkdir(parents=True, exist_ok=True)
        payload = _run_officecli(
            ["view", str(resolved), "html", "-o", str(out_path)],
            OFFICECLI_TIMEOUT_S,
        )
        if payload.get("ok") is not True:
            return _tool_message(payload, "office_render", call_id)
        if not out_path.is_file():
            payload = _error_payload(
                "渲染产物未生成",
                "render_failed",
                "检查文件是否有效，或使用 office_validate 与 office_view issues 排查",
            )
            return _tool_message(payload, "office_render", call_id)
        payload["format"] = "html"
        payload["output_path"] = str(out_path)
        return _tool_message(payload, "office_render", call_id)

    @tool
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
            _run_officecli(args, OFFICECLI_TIMEOUT_S),
            "office_help",
            call_id,
        )

    return [office_view, office_query, office_validate, office_render, office_help]


def _run_officecli(args: Sequence[str], timeout_s: int) -> dict[str, Any]:
    try:
        completed = _run_process(["officecli", *args, "--json"], timeout_s)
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


def _render_filename(output: str | None, stem: str) -> str | dict[str, Any]:
    if output is None:
        return f"{stem}.html"
    invalid = _error_payload("output 参数无效", "invalid_value", OUTPUT_NAME_SUGGESTION)
    if not isinstance(output, str) or not output.strip():
        return invalid
    name = output.strip()
    if name in {".", ".."} or "/" in name or "\\" in name or "\x00" in name:
        return invalid
    if not name.lower().endswith(".html"):
        name = f"{name}.html"
    return name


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
