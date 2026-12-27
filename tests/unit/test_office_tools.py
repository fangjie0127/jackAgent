from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import BaseTool

from jackagent.config import Config
from jackagent.core.runner import SessionRuntime
from jackagent.core.session import SessionStore, session_tmp_dir
from jackagent.security.paths import WorkspaceBoundary
from jackagent.security.policy import ApprovalChoice, ApprovalRequest
from jackagent.tools import office as office_module
from jackagent.tools.ask_user import non_interactive_ask
from jackagent.tools.office import (
    OfficeCliInfo,
    OfficeSettings,
    create_office_tools,
    parse_version,
)
from tests.unit.fakes import ScriptedChatModel

SESSION_ID = "20260101-000000-abcdef"
REAL_DETECT_OFFICECLI = office_module.detect_officecli


def _completed(
    stdout: str = "",
    stderr: str = "",
    returncode: int = 0,
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=["officecli"],
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )


class _FakeProcess:
    def __init__(self, responses: Sequence[subprocess.CompletedProcess[str] | Exception]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[list[str], int, tuple[str, ...]]] = []

    def __call__(
        self, args: list[str], timeout: int, env_passthrough: Collection[str]
    ) -> subprocess.CompletedProcess[str]:
        self.calls.append((list(args), timeout, tuple(env_passthrough)))
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def _tools(
    workdir: Path, *, view_max_rows: int = 500, env_passthrough: tuple[str, ...] = ()
) -> dict[str, BaseTool]:
    boundary = WorkspaceBoundary.from_paths(
        workdir,
        readonly_dirs=(session_tmp_dir(SESSION_ID),),
    )
    settings = OfficeSettings(
        boundary=boundary,
        session_id=SESSION_ID,
        view_max_rows=view_max_rows,
        env_passthrough=env_passthrough,
    )
    return {tool.name: tool for tool in create_office_tools(settings)}


_FakeRun = Callable[[list[str], int, Collection[str]], subprocess.CompletedProcess[str]]


def _call_tool(
    tool: BaseTool,
    args: dict[str, Any],
    call_id: str = "call_1",
) -> ToolMessage:
    result = tool.invoke(
        {
            "name": tool.name,
            "args": args,
            "id": call_id,
            "type": "tool_call",
        }
    )
    assert isinstance(result, ToolMessage)
    return result


def _payload(message: ToolMessage) -> dict[str, Any]:
    parsed: Any = json.loads(str(message.content))
    assert isinstance(parsed, dict)
    return parsed


def _patch_officecli_supported(monkeypatch: pytest.MonkeyPatch) -> None:
    info = OfficeCliInfo(path="/usr/bin/officecli", version="1.0.137", supported=True)
    monkeypatch.setattr(office_module, "detect_officecli", lambda env_passthrough: info)


def _docx(workdir: Path, name: str = "report.docx") -> Path:
    path = workdir / name
    path.write_text("placeholder", encoding="utf-8")
    return path


def _build_pdf(
    page_lines: Sequence[Sequence[str]],
    metadata: Mapping[str, str] | None = None,
) -> bytes:
    objects: list[bytes] = []
    page_count = len(page_lines)
    font_id = 3 + page_count * 2
    info_id = font_id + 1
    kids = " ".join(f"{3 + index * 2} 0 R" for index in range(page_count))
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {page_count} >>".encode())
    for index, lines in enumerate(page_lines):
        page_id = 3 + index * 2
        content_id = page_id + 1
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] "
            f"/Contents {content_id} 0 R "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> >>".encode()
        )
        operations = " ".join(f"({line}) Tj T*" for line in lines)
        stream = f"BT /F1 12 Tf 10 180 Td 14 TL {operations} ET".encode()
        objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    trailer_info = ""
    if metadata is not None:
        entries = " ".join(f"/{key} ({value})" for key, value in metadata.items())
        objects.append(f"<< {entries} >>".encode())
        trailer_info = f" /Info {info_id} 0 R"
    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{number} 0 obj\n".encode())
        out.extend(body)
        out.extend(b"\nendobj\n")
    xref_offset = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets:
        out.extend(f"{offset:010d} 00000 n \n".encode())
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R{trailer_info} >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n".encode()
    )
    return bytes(out)


def _runtime(
    workdir: Path, fake: ScriptedChatModel, *, tools_config: dict[str, Any] | None = None
) -> SessionRuntime:
    config = Config.model_validate(
        {
            "agent": {"approval": "auto"},
            "memory": {"auto_recall": False, "auto_retain": False},
            **({"tools": tools_config} if tools_config else {}),
        }
    )
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    return SessionRuntime(
        config=config,
        session=session,
        model_name="m",
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=None,
    )


def test_office_view_docx_builds_args_and_returns_success(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _docx(workdir)
    process = _FakeProcess([_completed('{"success": true, "data": {"content": "正文"}}')])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    message = _call_tool(tools["office_view"], {"path": "report.docx", "mode": "text"})

    assert process.calls == [
        (
            [
                "officecli",
                "view",
                str(source.resolve()),
                "text",
                "--max-lines",
                "500",
                "--json",
            ],
            120,
            (),
        )
    ]
    assert message.name == "office_view"
    assert message.tool_call_id == "call_1"
    assert message.status == "success"
    assert _payload(message) == {
        "ok": True,
        "data": {"success": True, "data": {"content": "正文"}},
    }


def test_office_create_builds_args_and_returns_path(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    process = _FakeProcess([_completed('{"success": true, "data": "Created"}')])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    message = _call_tool(tools["office_create"], {"path": "outputs/new.pptx"})

    target = (workdir / "outputs" / "new.pptx").resolve()
    assert process.calls == [(["officecli", "create", str(target), "--json"], 120, ())]
    assert target.parent.is_dir()
    assert message.name == "office_create"
    assert message.status == "success"
    payload = _payload(message)
    assert payload["ok"] is True
    assert payload["path"] == str(target)


def test_office_create_rejects_invalid_outside_and_non_office_paths(
    tmp_path: Path, workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    process = _FakeProcess([])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)
    outside = tmp_path / "escape.docx"

    outside_payload = _payload(_call_tool(tools["office_create"], {"path": str(outside)}))
    empty_payload = _payload(_call_tool(tools["office_create"], {"path": "  "}))
    pdf_payload = _payload(_call_tool(tools["office_create"], {"path": "doc.pdf"}))

    assert process.calls == []
    assert outside_payload["code"] == "path_outside_workspace"
    assert outside_payload["suggestion"] == "只能写入工作区允许目录内的文件"
    assert empty_payload["code"] == "invalid_value"
    assert pdf_payload["code"] == "unsupported_type"


def test_office_create_propagates_officecli_error_without_path(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    envelope = {"success": False, "error": {"error": "文件已存在", "code": "file_exists"}}
    process = _FakeProcess([_completed(json.dumps(envelope, ensure_ascii=False), "", 1)])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    message = _call_tool(tools["office_create"], {"path": "exists.docx"})

    assert message.status == "error"
    payload = _payload(message)
    assert payload["ok"] is False
    assert payload["code"] == "file_exists"
    assert "path" not in payload


@pytest.mark.parametrize("command", ["view", "delete", "raw", "move", "", "ADD"])
def test_office_edit_rejects_non_whitelisted_command(
    workdir: Path, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    process = _FakeProcess([])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    message = _call_tool(
        tools["office_edit"],
        {"command": command, "args": ["report.docx"]},
    )

    assert process.calls == []
    assert message.status == "error"
    payload = _payload(message)
    assert payload["code"] == "command_not_allowed"
    for allowed in ("add", "set", "remove", "batch", "merge", "raw-set"):
        assert allowed in payload["suggestion"]


@pytest.mark.parametrize("args", [[], ["  "], ["report.docx", " "]])
def test_office_edit_rejects_invalid_args(
    workdir: Path, monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    process = _FakeProcess([])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    payload = _payload(_call_tool(tools["office_edit"], {"command": "set", "args": args}))

    assert process.calls == []
    assert payload["code"] == "invalid_value"


def test_office_edit_batch_absolutizes_document_path(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _docx(workdir)
    process = _FakeProcess([_completed('{"success": true, "data": {"results": []}}')])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)
    commands = '[{"command":"set","path":"/body/p[1]","props":{"text":"你好"}}]'

    message = _call_tool(
        tools["office_edit"],
        {"command": "batch", "args": ["report.docx", "--commands", commands]},
    )

    assert process.calls == [
        (
            [
                "officecli",
                "batch",
                str(source.resolve()),
                "--commands",
                commands,
                "--json",
            ],
            120,
            (),
        )
    ]
    assert message.name == "office_edit"
    assert message.status == "success"


def test_office_edit_rejects_outside_path_and_pdf(
    tmp_path: Path, workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    process = _FakeProcess([])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)
    outside = tmp_path / "escape.docx"

    outside_payload = _payload(
        _call_tool(tools["office_edit"], {"command": "set", "args": [str(outside)]})
    )
    pdf_payload = _payload(
        _call_tool(tools["office_edit"], {"command": "set", "args": ["doc.pdf"]})
    )

    assert process.calls == []
    assert outside_payload["code"] == "path_outside_workspace"
    assert outside_payload["suggestion"] == "只能写入工作区允许目录内的文件"
    assert pdf_payload["code"] == "unsupported_type"


def test_office_edit_merge_resolves_template_and_output(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    template = _docx(workdir, "template.docx")
    process = _FakeProcess([_completed('{"success": true}')])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)
    data = '{"name":"jack"}'

    message = _call_tool(
        tools["office_edit"],
        {
            "command": "merge",
            "args": ["template.docx", "outputs/merged.docx", "--data", data],
        },
    )

    output = (workdir / "outputs" / "merged.docx").resolve()
    assert process.calls == [
        (
            [
                "officecli",
                "merge",
                str(template.resolve()),
                str(output),
                "--data",
                data,
                "--json",
            ],
            120,
            (),
        )
    ]
    assert message.status == "success"


def test_office_edit_merge_requires_output_argument(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    process = _FakeProcess([])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    payload = _payload(
        _call_tool(tools["office_edit"], {"command": "merge", "args": ["template.docx"]})
    )

    assert process.calls == []
    assert payload["code"] == "invalid_value"
    assert "merge" in payload["suggestion"]


def test_office_edit_merge_allows_template_in_readonly_dir(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    readonly_dir = session_tmp_dir(SESSION_ID)
    readonly_dir.mkdir(parents=True, exist_ok=True)
    template = readonly_dir / "template.docx"
    template.write_text("placeholder", encoding="utf-8")
    process = _FakeProcess([_completed('{"success": true}')])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    message = _call_tool(
        tools["office_edit"],
        {"command": "merge", "args": [str(template), "merged.docx", "--data", "{}"]},
    )

    assert message.status == "success"
    assert process.calls[0][0][2] == str(template.resolve())
    assert process.calls[0][0][3] == str((workdir / "merged.docx").resolve())


def test_office_view_outline_and_page_flags(workdir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _docx(workdir)
    process = _FakeProcess([_completed('{"success": true}'), _completed('{"success": true}')])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    _call_tool(tools["office_view"], {"path": "report.docx", "mode": "outline"})
    _call_tool(tools["office_view"], {"path": "report.docx", "mode": "text", "page": "2"})

    assert process.calls[0][0] == [
        "officecli",
        "view",
        str(source.resolve()),
        "outline",
        "--json",
    ]
    assert process.calls[1][0] == [
        "officecli",
        "view",
        str(source.resolve()),
        "text",
        "--page",
        "2",
        "--max-lines",
        "500",
        "--json",
    ]


def test_office_view_json_error_envelope_returns_structured_error(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    envelope = {
        "success": False,
        "error": {
            "error": "无法打开文件",
            "code": "invalid_document",
            "suggestion": "先运行 office_validate",
        },
        "warnings": ["兼容模式"],
    }
    process = _FakeProcess(
        [_completed(json.dumps(envelope, ensure_ascii=False), "detail: broken xml", 1)]
    )
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    message = _call_tool(tools["office_view"], {"path": "report.docx", "mode": "text"})

    assert message.status == "error"
    assert _payload(message) == {
        "ok": False,
        "error": "无法打开文件",
        "code": "invalid_document",
        "suggestion": "先运行 office_validate",
        "exit_code": 1,
        "stderr_summary": "detail: broken xml",
        "warnings": ["兼容模式"],
    }


def test_office_view_json_error_string_envelope_uses_defaults(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    process = _FakeProcess([_completed('{"success": false, "error": "内部错误"}', "", 2)])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    payload = _payload(_call_tool(tools["office_view"], {"path": "report.docx", "mode": "text"}))

    assert payload["ok"] is False
    assert payload["error"] == "内部错误"
    assert payload["suggestion"] == "检查文件路径与格式，或调用 office_help 查看命令用法。"
    assert payload["exit_code"] == 2
    assert "code" not in payload
    assert "stderr_summary" not in payload


def test_office_view_non_json_failure_returns_stderr_summary(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    process = _FakeProcess([_completed("some text", "fatal: broken file", 2)])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    payload = _payload(_call_tool(tools["office_view"], {"path": "report.docx", "mode": "text"}))

    assert payload["ok"] is False
    assert payload["error"] == "officecli 调用失败"
    assert payload["code"] == "officecli_failed"
    assert payload["suggestion"] == "检查文件路径与格式，或调用 office_help 查看命令用法。"
    assert payload["exit_code"] == 2
    assert payload["stderr_summary"] == "fatal: broken file"


def test_office_view_non_json_failure_falls_back_to_stdout_tail(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    process = _FakeProcess([_completed("stdout failure detail", "", 1)])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    payload = _payload(_call_tool(tools["office_view"], {"path": "report.docx", "mode": "text"}))

    assert payload["stderr_summary"] == "stdout failure detail"


def test_office_view_non_json_success_returns_output(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    process = _FakeProcess([_completed("plain output")])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    message = _call_tool(tools["office_view"], {"path": "report.docx", "mode": "text"})

    assert message.status == "success"
    assert _payload(message) == {"ok": True, "data": {"output": "plain output"}}


def test_office_view_timeout_returns_structured_error(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    process = _FakeProcess([subprocess.TimeoutExpired(cmd="officecli", timeout=120)])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    message = _call_tool(tools["office_view"], {"path": "report.docx", "mode": "text"})

    assert message.status == "error"
    payload = _payload(message)
    assert payload["ok"] is False
    assert payload["error"] == "officecli 执行超时"
    assert payload["code"] == "timeout"
    assert payload["suggestion"] == "检查文件是否过大或损坏，或缩小查询范围"


def test_office_view_missing_binary_returns_structured_error(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    process = _FakeProcess([FileNotFoundError("officecli")])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    message = _call_tool(tools["office_view"], {"path": "report.docx", "mode": "text"})

    assert message.status == "error"
    payload = _payload(message)
    assert payload["ok"] is False
    assert payload["error"] == "officecli 不可用"
    assert payload["code"] == "officecli_missing"
    assert "PATH" in payload["suggestion"]


def test_office_view_rejects_path_outside_workspace_without_subprocess(
    tmp_path: Path, workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path / "secret.docx"
    outside.write_text("secret", encoding="utf-8")
    process = _FakeProcess([])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    message = _call_tool(tools["office_view"], {"path": str(outside), "mode": "text"})

    assert process.calls == []
    assert message.status == "error"
    payload = _payload(message)
    assert payload["ok"] is False
    assert payload["error"] == "工具调用被拒绝"
    assert payload["code"] == "path_outside_workspace"
    assert "路径越界" in payload["reason"]
    assert str(workdir.resolve()) in payload["allowed_dirs"]
    assert payload["suggestion"] == "只能读取工作区允许目录内的文件"


def test_office_view_missing_file_returns_error(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    process = _FakeProcess([])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    payload = _payload(_call_tool(tools["office_view"], {"path": "missing.docx", "mode": "text"}))

    assert process.calls == []
    assert payload["code"] == "file_not_found"
    assert "missing.docx" in payload["suggestion"]


def test_office_view_empty_path_returns_invalid_value(workdir: Path) -> None:
    tools = _tools(workdir)

    payload = _payload(_call_tool(tools["office_view"], {"path": "  ", "mode": "text"}))

    assert payload["code"] == "invalid_value"


def test_office_view_invalid_mode_returns_error(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    process = _FakeProcess([])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    payload = _payload(_call_tool(tools["office_view"], {"path": "report.docx", "mode": "bogus"}))

    assert process.calls == []
    assert payload["code"] == "invalid_value"
    assert "outline" in payload["suggestion"]


def test_office_view_unsupported_extension_returns_error(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (workdir / "notes.txt").write_text("text", encoding="utf-8")
    process = _FakeProcess([])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    payload = _payload(_call_tool(tools["office_view"], {"path": "notes.txt", "mode": "text"}))

    assert process.calls == []
    assert payload["code"] == "unsupported_type"
    assert payload["suggestion"] == "支持 docx、xlsx、pptx 与 pdf 文件"


def test_office_query_get_and_query_build_expected_args(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _docx(workdir)
    process = _FakeProcess([_completed('{"success": true}'), _completed('{"success": true}')])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    _call_tool(
        tools["office_query"],
        {"path": "report.docx", "selector": "/body/tbl[1]", "depth": 2},
    )
    _call_tool(
        tools["office_query"],
        {"path": "report.docx", "selector": "table", "find": True},
    )

    assert process.calls[0][0] == [
        "officecli",
        "get",
        str(source.resolve()),
        "/body/tbl[1]",
        "--depth",
        "2",
        "--json",
    ]
    assert process.calls[1][0] == [
        "officecli",
        "query",
        str(source.resolve()),
        "table",
        "--find",
        "--json",
    ]


def test_office_query_json_array_returns_parsed_data(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    rows = [{"tag": "paragraph", "path": "/body/p[1]", "attributes": {"text": "标题"}}]
    process = _FakeProcess([_completed(json.dumps(rows, ensure_ascii=False))])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    message = _call_tool(tools["office_query"], {"path": "report.docx", "selector": "paragraph"})

    assert message.status == "success"
    assert _payload(message) == {"ok": True, "data": rows}


def test_office_query_json_array_nonzero_exit_returns_structured_error(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    rows = [{"tag": "paragraph", "path": "/body/p[1]", "attributes": {"text": "标题"}}]
    process = _FakeProcess([_completed(json.dumps(rows, ensure_ascii=False), "query failed", 3)])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    message = _call_tool(tools["office_query"], {"path": "report.docx", "selector": "paragraph"})

    assert message.status == "error"
    assert _payload(message) == {
        "ok": False,
        "error": "officecli 调用失败",
        "code": "officecli_failed",
        "suggestion": "检查文件路径与格式，或调用 office_help 查看命令用法。",
        "exit_code": 3,
        "stderr_summary": "query failed",
    }


def test_office_query_rejects_invalid_depth_and_empty_selector(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    process = _FakeProcess([])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    bad_depth = _payload(
        _call_tool(
            tools["office_query"],
            {"path": "report.docx", "selector": "/body", "depth": 0},
        )
    )
    empty_selector = _payload(
        _call_tool(tools["office_query"], {"path": "report.docx", "selector": " "})
    )

    assert process.calls == []
    assert bad_depth["code"] == "invalid_value"
    assert empty_selector["code"] == "invalid_value"


def test_office_query_and_validate_reject_pdf(workdir: Path) -> None:
    (workdir / "doc.pdf").write_bytes(_build_pdf([["Page one"]]))
    tools = _tools(workdir)

    query_payload = _payload(
        _call_tool(tools["office_query"], {"path": "doc.pdf", "selector": "/body"})
    )
    validate_payload = _payload(_call_tool(tools["office_validate"], {"path": "doc.pdf"}))

    for payload in (query_payload, validate_payload):
        assert payload["code"] == "unsupported_type"
        assert payload["suggestion"] == "PDF 仅支持通过 office_view 读取（mode=text 或 stats）"


def test_office_validate_builds_expected_args(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _docx(workdir)
    process = _FakeProcess([_completed('{"success": true, "data": {"issues": []}}')])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    message = _call_tool(tools["office_validate"], {"path": "report.docx"})

    assert process.calls[0][0] == [
        "officecli",
        "validate",
        str(source.resolve()),
        "--json",
    ]
    assert message.status == "success"
    assert _payload(message)["ok"] is True


def _render_process(
    calls: list[list[str]],
    *,
    create: bool = True,
) -> _FakeRun:
    def run(
        args: list[str], timeout: int, env_passthrough: Collection[str]
    ) -> subprocess.CompletedProcess[str]:
        calls.append(list(args))
        if create:
            out_path = Path(args[args.index("-o") + 1])
            out_path.write_text("<html></html>", encoding="utf-8")
        return _completed('{"success": true}')

    return run


def test_office_render_writes_html_to_session_tmp_dir(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _docx(workdir)
    calls: list[list[str]] = []
    monkeypatch.setattr(office_module, "_run_process", _render_process(calls))
    tools = _tools(workdir)

    message = _call_tool(tools["office_render"], {"path": "report.docx"})

    expected = session_tmp_dir(SESSION_ID) / "render" / "report.html"
    assert message.status == "success"
    payload = _payload(message)
    assert payload["ok"] is True
    assert payload["format"] == "html"
    assert payload["output_path"] == str(expected.resolve())
    assert expected.is_file()
    assert not (workdir / "report.html").exists()
    assert calls[0] == [
        "officecli",
        "view",
        str(source.resolve()),
        "html",
        "-o",
        str(expected.resolve()),
        "--json",
    ]


def test_office_render_appends_html_suffix_for_custom_output(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    calls: list[list[str]] = []
    monkeypatch.setattr(office_module, "_run_process", _render_process(calls))
    tools = _tools(workdir)

    payload = _payload(
        _call_tool(tools["office_render"], {"path": "report.docx", "output": "preview"})
    )

    expected = session_tmp_dir(SESSION_ID) / "render" / "preview.html"
    assert payload["output_path"] == str(expected.resolve())
    assert expected.is_file()


@pytest.mark.parametrize(
    "output",
    ["../evil.html", "sub/evil.html", "sub\\evil.html", "..", ".", "bad\x00.html", " "],
)
def test_office_render_rejects_output_with_path_or_invalid_name(
    workdir: Path, monkeypatch: pytest.MonkeyPatch, output: str
) -> None:
    _docx(workdir)
    calls: list[list[str]] = []
    monkeypatch.setattr(office_module, "_run_process", _render_process(calls))
    tools = _tools(workdir)

    payload = _payload(
        _call_tool(tools["office_render"], {"path": "report.docx", "output": output})
    )

    assert calls == []
    assert payload["code"] == "invalid_value"
    assert (
        payload["suggestion"]
        == "output 只能是文件名，不能包含路径分隔符；渲染产物固定写入会话临时目录"
    )


def test_office_render_rejects_unsupported_format(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    calls: list[list[str]] = []
    monkeypatch.setattr(office_module, "_run_process", _render_process(calls))
    tools = _tools(workdir)

    payload = _payload(_call_tool(tools["office_render"], {"path": "report.docx", "format": "svg"}))

    assert calls == []
    assert payload["code"] == "invalid_value"
    assert payload["suggestion"] == "当前支持 html 或 png 格式"


def test_office_render_missing_output_file_returns_render_failed(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    calls: list[list[str]] = []
    monkeypatch.setattr(office_module, "_run_process", _render_process(calls, create=False))
    tools = _tools(workdir)

    payload = _payload(_call_tool(tools["office_render"], {"path": "report.docx"}))

    assert payload["code"] == "render_failed"
    assert "office_validate" in payload["suggestion"]


def _png_render_process(
    calls: list[list[str]],
    *,
    create: bool = True,
) -> _FakeRun:
    def run(
        args: list[str], timeout: int, env_passthrough: Collection[str]
    ) -> subprocess.CompletedProcess[str]:
        calls.append(list(args))
        if create:
            out_path = Path(args[args.index("-o") + 1])
            out_path.write_bytes(b"\x89PNG\r\n\x1a\n")
        return _completed('{"success": true}')

    return run


def test_office_render_png_with_browser_and_page_flag(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _docx(workdir)
    calls: list[list[str]] = []
    monkeypatch.setattr(office_module, "_run_process", _png_render_process(calls))
    monkeypatch.setattr(office_module, "detect_headless_browser", lambda: "/usr/bin/google-chrome")
    tools = _tools(workdir)

    message = _call_tool(
        tools["office_render"],
        {"path": "report.docx", "format": "png", "page": "1-2"},
    )

    expected = session_tmp_dir(SESSION_ID) / "render" / "report.png"
    assert message.status == "success"
    payload = _payload(message)
    assert payload["ok"] is True
    assert payload["format"] == "png"
    assert payload["output_path"] == str(expected.resolve())
    assert "degraded" not in payload
    assert expected.is_file()
    assert calls[0] == [
        "officecli",
        "view",
        str(source.resolve()),
        "screenshot",
        "-o",
        str(expected.resolve()),
        "--page",
        "1-2",
        "--json",
    ]


def test_office_render_png_appends_png_suffix_for_custom_output(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    calls: list[list[str]] = []
    monkeypatch.setattr(office_module, "_run_process", _png_render_process(calls))
    monkeypatch.setattr(office_module, "detect_headless_browser", lambda: "/usr/bin/chromium")
    tools = _tools(workdir)

    payload = _payload(
        _call_tool(
            tools["office_render"],
            {"path": "report.docx", "format": "png", "output": "preview"},
        )
    )

    expected = session_tmp_dir(SESSION_ID) / "render" / "preview.png"
    assert payload["format"] == "png"
    assert payload["output_path"] == str(expected.resolve())
    assert expected.is_file()
    assert calls[0][:5] == [
        "officecli",
        "view",
        str((workdir / "report.docx").resolve()),
        "screenshot",
        "-o",
    ]


def test_office_render_png_degrades_to_html_without_browser(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _docx(workdir)
    calls: list[list[str]] = []
    monkeypatch.setattr(office_module, "_run_process", _render_process(calls))
    monkeypatch.setattr(office_module, "detect_headless_browser", lambda: None)
    tools = _tools(workdir)

    message = _call_tool(
        tools["office_render"],
        {"path": "report.docx", "format": "png", "output": "slide.png"},
    )

    expected = session_tmp_dir(SESSION_ID) / "render" / "slide.html"
    assert message.status == "success"
    payload = _payload(message)
    assert payload["ok"] is True
    assert payload["format"] == "html"
    assert payload["requested_format"] == "png"
    assert payload["degraded"] is True
    assert payload["output_path"] == str(expected.resolve())
    assert "headless 浏览器" in payload["suggestion"]
    assert expected.is_file()
    assert calls[0] == [
        "officecli",
        "view",
        str(source.resolve()),
        "html",
        "-o",
        str(expected.resolve()),
        "--json",
    ]


def test_office_render_png_missing_output_file_returns_render_failed(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    calls: list[list[str]] = []
    monkeypatch.setattr(office_module, "_run_process", _png_render_process(calls, create=False))
    monkeypatch.setattr(office_module, "detect_headless_browser", lambda: "/usr/bin/google-chrome")
    tools = _tools(workdir)

    payload = _payload(_call_tool(tools["office_render"], {"path": "report.docx", "format": "png"}))

    assert payload["code"] == "render_failed"


PNG_COMPLETE = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16 + b"\x00\x00\x00\x00IEND\xaeB`\x82"


def _png_screenshot_failure_process(
    calls: list[list[str]],
    png_bytes: bytes | None,
) -> _FakeRun:
    envelope = json.dumps(
        {
            "success": False,
            "error": {
                "error": "chrome: Teardown watchdog expired; recording dump and terminating.",
                "code": "no_screenshot_backend",
            },
        }
    )

    def run(
        args: list[str], timeout: int, env_passthrough: Collection[str]
    ) -> subprocess.CompletedProcess[str]:
        calls.append(list(args))
        if png_bytes is not None:
            out_path = Path(args[args.index("-o") + 1])
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(png_bytes)
        return _completed(envelope, "", 1)

    return run


def test_office_render_png_accepts_complete_png_after_no_screenshot_backend(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    calls: list[list[str]] = []
    monkeypatch.setattr(
        office_module,
        "_run_process",
        _png_screenshot_failure_process(calls, PNG_COMPLETE),
    )
    monkeypatch.setattr(office_module, "detect_headless_browser", lambda: "/usr/bin/google-chrome")
    tools = _tools(workdir)

    message = _call_tool(tools["office_render"], {"path": "report.docx", "format": "png"})

    expected = session_tmp_dir(SESSION_ID) / "render" / "report.png"
    assert len(calls) == 1
    assert message.status == "success"
    payload = _payload(message)
    assert payload["ok"] is True
    assert payload["format"] == "png"
    assert payload["output_path"] == str(expected.resolve())
    assert "teardown watchdog" in payload["warning"]
    assert "no_screenshot_backend" in payload["warning"]
    assert expected.read_bytes() == PNG_COMPLETE


def test_office_render_png_failure_without_output_returns_error(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    calls: list[list[str]] = []
    monkeypatch.setattr(
        office_module,
        "_run_process",
        _png_screenshot_failure_process(calls, None),
    )
    monkeypatch.setattr(office_module, "detect_headless_browser", lambda: "/usr/bin/google-chrome")
    tools = _tools(workdir)

    message = _call_tool(tools["office_render"], {"path": "report.docx", "format": "png"})

    assert message.status == "error"
    payload = _payload(message)
    assert payload["ok"] is False
    assert payload["code"] == "no_screenshot_backend"
    assert "output_path" not in payload


@pytest.mark.parametrize(
    "png_bytes",
    [
        PNG_COMPLETE[:-12],
        b"\x00" * 8 + PNG_COMPLETE[-12:],
        PNG_COMPLETE[:12],
    ],
)
def test_office_render_png_rejects_incomplete_artifact(
    workdir: Path, monkeypatch: pytest.MonkeyPatch, png_bytes: bytes
) -> None:
    _docx(workdir)
    calls: list[list[str]] = []
    monkeypatch.setattr(
        office_module,
        "_run_process",
        _png_screenshot_failure_process(calls, png_bytes),
    )
    monkeypatch.setattr(office_module, "detect_headless_browser", lambda: "/usr/bin/google-chrome")
    tools = _tools(workdir)

    message = _call_tool(tools["office_render"], {"path": "report.docx", "format": "png"})

    assert message.status == "error"
    payload = _payload(message)
    assert payload["ok"] is False
    assert payload["code"] == "no_screenshot_backend"


def test_office_render_png_removes_stale_output_before_screenshot(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    stale = session_tmp_dir(SESSION_ID) / "render" / "report.png"
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_bytes(PNG_COMPLETE)
    calls: list[list[str]] = []
    monkeypatch.setattr(
        office_module,
        "_run_process",
        _png_screenshot_failure_process(calls, None),
    )
    monkeypatch.setattr(office_module, "detect_headless_browser", lambda: "/usr/bin/google-chrome")
    tools = _tools(workdir)

    message = _call_tool(tools["office_render"], {"path": "report.docx", "format": "png"})

    assert message.status == "error"
    payload = _payload(message)
    assert payload["ok"] is False
    assert payload["code"] == "no_screenshot_backend"
    assert not stale.exists()


def test_office_render_rejects_empty_page(workdir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _docx(workdir)
    calls: list[list[str]] = []
    monkeypatch.setattr(office_module, "_run_process", _render_process(calls))
    monkeypatch.setattr(office_module, "detect_headless_browser", lambda: "/usr/bin/google-chrome")
    tools = _tools(workdir)

    payload = _payload(
        _call_tool(tools["office_render"], {"path": "report.docx", "format": "png", "page": " "})
    )

    assert calls == []
    assert payload["code"] == "invalid_value"


def test_office_help_builds_args_and_returns_text_output(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    process = _FakeProcess(
        [
            _completed("Usage: officecli help"),
            _completed('{"success": true, "data": {"usage": "view docx paragraph"}}'),
        ]
    )
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    first = _call_tool(tools["office_help"], {})
    second = _call_tool(
        tools["office_help"],
        {"format": " docx ", "verb": "view", "type": "paragraph"},
    )

    assert process.calls[0][0] == ["officecli", "help", "--json"]
    assert _payload(first) == {"ok": True, "data": {"output": "Usage: officecli help"}}
    assert process.calls[1][0] == [
        "officecli",
        "help",
        "docx",
        "view",
        "paragraph",
        "--json",
    ]
    assert _payload(second)["ok"] is True


def test_office_help_rejects_invalid_combinations(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    process = _FakeProcess([])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    type_without_verb = _payload(
        _call_tool(tools["office_help"], {"format": "docx", "type": "paragraph"})
    )
    verb_without_format = _payload(_call_tool(tools["office_help"], {"verb": "view"}))
    empty_format = _payload(_call_tool(tools["office_help"], {"format": ""}))

    assert process.calls == []
    for payload in (type_without_verb, verb_without_format, empty_format):
        assert payload["code"] == "invalid_value"


def test_office_view_pdf_reads_all_pages(workdir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf_path = workdir / "doc.pdf"
    pdf_path.write_bytes(_build_pdf([["Hello page one"], ["Hello page two"]]))
    process = _FakeProcess([])
    monkeypatch.setattr(office_module, "_run_process", process)
    tools = _tools(workdir)

    message = _call_tool(tools["office_view"], {"path": "doc.pdf", "mode": "text"})

    assert process.calls == []
    assert message.status == "success"
    payload = _payload(message)
    assert payload["ok"] is True
    data = payload["data"]
    assert data["page_count"] == 2
    assert data["pages"] == [
        {"page": 1, "text": "Hello page one", "truncated": False},
        {"page": 2, "text": "Hello page two", "truncated": False},
    ]


def test_office_view_pdf_page_selection(workdir: Path) -> None:
    (workdir / "doc.pdf").write_bytes(_build_pdf([["Page one"], ["Page two"]]))
    tools = _tools(workdir)

    single = _payload(
        _call_tool(tools["office_view"], {"path": "doc.pdf", "mode": "text", "page": "1"})
    )
    ranged = _payload(
        _call_tool(tools["office_view"], {"path": "doc.pdf", "mode": "text", "page": "1-2"})
    )

    assert [page["page"] for page in single["data"]["pages"]] == [1]
    assert single["data"]["pages"][0]["text"] == "Page one"
    assert [page["page"] for page in ranged["data"]["pages"]] == [1, 2]


def test_office_view_pdf_stats_returns_page_count_and_metadata(workdir: Path) -> None:
    (workdir / "doc.pdf").write_bytes(
        _build_pdf([["Page one"], ["Page two"]], metadata={"Title": "Test Doc"})
    )
    tools = _tools(workdir)

    payload = _payload(_call_tool(tools["office_view"], {"path": "doc.pdf", "mode": "stats"}))

    assert payload["ok"] is True
    assert payload["data"]["page_count"] == 2
    assert payload["data"]["metadata"]["/Title"] == "Test Doc"
    assert all(
        isinstance(key, str) and isinstance(value, str)
        for key, value in payload["data"]["metadata"].items()
    )


def test_office_view_pdf_truncates_lines_over_max_rows(workdir: Path) -> None:
    (workdir / "doc.pdf").write_bytes(_build_pdf([["Line one", "Line two", "Line three"]]))
    tools = _tools(workdir, view_max_rows=2)

    payload = _payload(_call_tool(tools["office_view"], {"path": "doc.pdf", "mode": "text"}))

    page = payload["data"]["pages"][0]
    assert page["truncated"] is True
    assert page["text"] == "Line one\nLine two\n...（本页超过 2 行，已截断）..."
    assert "Line three" not in page["text"]


@pytest.mark.parametrize("page", ["3", "0", "2-1", "abc", "1-3", ""])
def test_office_view_pdf_invalid_page_selection(workdir: Path, page: str) -> None:
    (workdir / "doc.pdf").write_bytes(_build_pdf([["Page one"], ["Page two"]]))
    tools = _tools(workdir)

    payload = _payload(
        _call_tool(tools["office_view"], {"path": "doc.pdf", "mode": "text", "page": page})
    )

    assert payload["code"] == "invalid_value"
    assert "1-2" in payload["suggestion"]


def test_office_view_pdf_invalid_file_returns_invalid_pdf(workdir: Path) -> None:
    (workdir / "broken.pdf").write_bytes(b"not a pdf")
    tools = _tools(workdir)

    payload = _payload(_call_tool(tools["office_view"], {"path": "broken.pdf", "mode": "text"}))

    assert payload["code"] == "invalid_pdf"
    assert payload["reason"]
    assert payload["suggestion"] == "确认文件是有效的 PDF 文件"


def test_office_view_pdf_unsupported_mode_returns_error(workdir: Path) -> None:
    (workdir / "doc.pdf").write_bytes(_build_pdf([["Page one"]]))
    tools = _tools(workdir)

    payload = _payload(_call_tool(tools["office_view"], {"path": "doc.pdf", "mode": "outline"}))

    assert payload["code"] == "invalid_value"
    assert payload["suggestion"] == "PDF 支持 text 或 stats 模式"


def test_office_view_pdf_zero_pages_returns_error(workdir: Path) -> None:
    (workdir / "empty.pdf").write_bytes(_build_pdf([]))
    tools = _tools(workdir)

    payload = _payload(_call_tool(tools["office_view"], {"path": "empty.pdf", "mode": "text"}))

    assert payload["code"] == "invalid_value"


def test_parse_version_extracts_first_semver() -> None:
    assert parse_version("officecli 1.0.137") == (1, 0, 137)
    assert parse_version("v2.3.4-beta") == (2, 3, 4)
    assert parse_version("no version here") is None
    assert parse_version("1.2") is None


def test_detect_officecli_returns_none_when_binary_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(office_module, "_officecli_path", lambda: None)

    assert REAL_DETECT_OFFICECLI(()) is None


def test_detect_officecli_reports_supported_version(monkeypatch: pytest.MonkeyPatch) -> None:
    process = _FakeProcess([_completed("officecli 1.0.137\n")])
    monkeypatch.setattr(office_module, "_officecli_path", lambda: "/usr/bin/officecli")
    monkeypatch.setattr(office_module, "_run_process", process)

    info = REAL_DETECT_OFFICECLI(("OFFICE_PROBE_KEY",))

    assert info == OfficeCliInfo(path="/usr/bin/officecli", version="1.0.137", supported=True)
    assert process.calls == [(["/usr/bin/officecli", "--version"], 10, ("OFFICE_PROBE_KEY",))]


def test_detect_officecli_reports_old_version(monkeypatch: pytest.MonkeyPatch) -> None:
    process = _FakeProcess([_completed("officecli 1.0.136\n")])
    monkeypatch.setattr(office_module, "_officecli_path", lambda: "/usr/bin/officecli")
    monkeypatch.setattr(office_module, "_run_process", process)

    info = REAL_DETECT_OFFICECLI(())

    assert info == OfficeCliInfo(path="/usr/bin/officecli", version="1.0.136", supported=False)


def test_detect_officecli_handles_unparsable_or_failing_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(office_module, "_officecli_path", lambda: "/usr/bin/officecli")
    monkeypatch.setattr(
        office_module,
        "_run_process",
        _FakeProcess([_completed("dev build")]),
    )
    unparsable = REAL_DETECT_OFFICECLI(())
    monkeypatch.setattr(
        office_module,
        "_run_process",
        _FakeProcess([_completed("1.0.200", "", 1)]),
    )
    failing = REAL_DETECT_OFFICECLI(())

    assert unparsable == OfficeCliInfo(path="/usr/bin/officecli", version=None, supported=False)
    assert failing == OfficeCliInfo(path="/usr/bin/officecli", version=None, supported=False)


def test_detect_officecli_handles_process_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(office_module, "_officecli_path", lambda: "/usr/bin/officecli")
    monkeypatch.setattr(
        office_module,
        "_run_process",
        _FakeProcess([FileNotFoundError("officecli")]),
    )

    assert REAL_DETECT_OFFICECLI(()) == OfficeCliInfo(
        path="/usr/bin/officecli",
        version=None,
        supported=False,
    )


def test_office_tools_available_requires_supported_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    info: OfficeCliInfo | None = OfficeCliInfo(path="/x", version="1.0.137", supported=True)
    received: list[Collection[str]] = []

    def detect(env_passthrough: Collection[str]) -> OfficeCliInfo | None:
        received.append(env_passthrough)
        return info

    monkeypatch.setattr(office_module, "detect_officecli", detect)
    assert office_module.office_tools_available(("OFFICE_PROBE_KEY",)) is True

    info = OfficeCliInfo(path="/x", version="1.0.100", supported=False)
    assert office_module.office_tools_available(()) is False

    info = None
    assert office_module.office_tools_available(()) is False
    assert received == [("OFFICE_PROBE_KEY",), (), ()]


def test_run_process_filters_secret_env_and_applies_passthrough(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OFFICE_PROBE_API_KEY", "dropped-secret")
    monkeypatch.setenv("office_probe_token", "kept-token")
    monkeypatch.setenv("OFFICE_PROBE_PLAIN", "kept-plain")
    captured: dict[str, Any] = {}

    def fake_run(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        captured.update(kwargs)
        return _completed()

    monkeypatch.setattr(subprocess, "run", fake_run)

    office_module._run_process(["officecli"], 5, ("office_probe_token",))

    env = captured["env"]
    assert "OFFICE_PROBE_API_KEY" not in env
    assert env["office_probe_token"] == "kept-token"
    assert env["OFFICE_PROBE_PLAIN"] == "kept-plain"
    assert env["PATH"]
    assert env["OFFICECLI_RESIDENT_FLUSH"] == "each"
    assert env["OFFICECLI_SKIP_UPDATE"] == "1"
    assert captured["timeout"] == 5


def test_office_tools_pass_env_passthrough_to_officecli(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docx(workdir)
    render_html = (session_tmp_dir(SESSION_ID) / "render" / "report.html").resolve()
    render_html.parent.mkdir(parents=True, exist_ok=True)
    render_html.write_text("<html></html>", encoding="utf-8")
    process = _FakeProcess([_completed('{"success": true}') for _ in range(4)])
    monkeypatch.setattr(office_module, "_run_process", process)
    monkeypatch.setattr(office_module, "detect_headless_browser", lambda: None)
    tools = _tools(workdir, env_passthrough=("OFFICE_PROBE_KEY",))

    for name, args in (
        ("office_validate", {"path": "report.docx"}),
        ("office_create", {"path": "out.docx"}),
        ("office_edit", {"command": "add", "args": ["report.docx", "/body", "--type", "p"]}),
        ("office_render", {"path": "report.docx"}),
    ):
        assert _payload(_call_tool(tools[name], args))["ok"] is True

    assert [passthrough for _args, _timeout, passthrough in process.calls] == [
        ("OFFICE_PROBE_KEY",)
    ] * 4


def test_runtime_passes_shell_env_passthrough_to_office_tools(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_officecli_supported(monkeypatch)
    process = _FakeProcess([_completed('{"success": true, "data": "Created"}')])
    monkeypatch.setattr(office_module, "_run_process", process)
    fake = ScriptedChatModel(
        script=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "office_create",
                        "args": {"path": "report.docx"},
                        "id": "c1",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content="完成"),
        ]
    )
    runtime = _runtime(workdir, fake, tools_config={"shell_env_passthrough": ["OFFICE_PROBE_KEY"]})

    events = list(runtime.run_turn("创建文档"))

    assert all(event.type != "approval_required" for event in events)
    assert [passthrough for _args, _timeout, passthrough in process.calls] == [
        ("OFFICE_PROBE_KEY",)
    ]


def test_runtime_binds_office_tools_when_officecli_available(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_officecli_supported(monkeypatch)
    fake = ScriptedChatModel(script=[AIMessage(content="回答")])
    runtime = _runtime(workdir, fake)

    list(runtime.run_turn("你好"))

    bound = set(fake.bound_tool_names[-1])
    assert {
        "office_view",
        "office_query",
        "office_validate",
        "office_render",
        "office_help",
        "office_create",
        "office_edit",
    } <= bound


def test_runtime_omits_office_tools_when_officecli_missing(workdir: Path) -> None:
    fake = ScriptedChatModel(script=[AIMessage(content="回答")])
    runtime = _runtime(workdir, fake)

    list(runtime.run_turn("你好"))

    bound = set(fake.bound_tool_names[-1])
    assert not any(name.startswith("office_") for name in bound)
    assert "read_file" in bound


def test_runtime_office_view_error_then_retry_succeeds(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_officecli_supported(monkeypatch)
    _docx(workdir)
    error_envelope = {
        "success": False,
        "error": {
            "error": "文件损坏",
            "code": "invalid_document",
            "suggestion": "先运行 office_validate",
        },
    }
    process = _FakeProcess(
        [
            _completed(json.dumps(error_envelope, ensure_ascii=False), "detail: broken xml", 1),
            _completed('{"success": true, "data": {"content": "合同正文"}}'),
        ]
    )
    monkeypatch.setattr(office_module, "_run_process", process)
    fake = ScriptedChatModel(
        script=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "office_view",
                        "args": {"path": "report.docx", "mode": "text"},
                        "id": "call_1",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "office_view",
                        "args": {"path": "report.docx", "mode": "text"},
                        "id": "call_2",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content="读取完成"),
        ]
    )
    runtime = _runtime(workdir, fake)

    events = list(runtime.run_turn("读取合同"))

    ends = [event for event in events if event.type == "tool_call_end"]
    assert len(ends) == 2
    first = ends[0]
    assert first.ok is False
    first_payload = json.loads(first.text or "")
    assert first_payload["ok"] is False
    assert first_payload["error"] == "文件损坏"
    assert first_payload["code"] == "invalid_document"
    assert first_payload["suggestion"] == "先运行 office_validate"
    assert first_payload["exit_code"] == 1
    assert first_payload["stderr_summary"] == "detail: broken xml"
    second = ends[1]
    assert second.ok is True
    second_payload = json.loads(second.text or "")
    assert second_payload["ok"] is True
    assert second_payload["data"]["data"]["content"] == "合同正文"
    assert [call[1] for call in process.calls] == [120, 120]


def _approval_runtime(
    workdir: Path,
    fake: ScriptedChatModel,
    approve: Callable[[ApprovalRequest], ApprovalChoice],
) -> SessionRuntime:
    config = Config.model_validate(
        {
            "agent": {"approval": "ask"},
            "memory": {"auto_recall": False, "auto_retain": False},
        }
    )
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    return SessionRuntime(
        config=config,
        session=session,
        model_name="m",
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=None,
        approve=approve,
    )


def test_office_write_tools_trigger_ask_approval(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_officecli_supported(monkeypatch)
    _docx(workdir)
    process = _FakeProcess(
        [
            _completed('{"success": true, "data": "Created"}'),
            _completed('{"success": true, "data": {"results": []}}'),
        ]
    )
    monkeypatch.setattr(office_module, "_run_process", process)
    fake = ScriptedChatModel(
        script=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "office_create",
                        "args": {"path": "out.docx"},
                        "id": "c1",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "office_edit",
                        "args": {
                            "command": "set",
                            "args": ["report.docx", "/body/p[1]", "--prop", "text=你好"],
                        },
                        "id": "c2",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content="完成"),
        ]
    )
    asked: list[ApprovalRequest] = []

    def approve(request: ApprovalRequest) -> ApprovalChoice:
        asked.append(request)
        return ApprovalChoice.ALLOW

    runtime = _approval_runtime(workdir, fake, approve)

    events = list(runtime.run_turn("写文档"))

    approvals = [event for event in events if event.type == "approval_required"]
    assert [event.tool for event in approvals] == ["office_create", "office_edit"]
    assert [event.risk for event in approvals] == ["write", "write"]
    assert "路径：out.docx" in (approvals[0].message or "")
    assert "命令：set" in (approvals[1].message or "")
    assert "参数：" in (approvals[1].message or "")
    assert [request.tool for request in asked] == ["office_create", "office_edit"]
    assert all(request.can_remember for request in asked)
    ends = [event for event in events if event.type == "tool_call_end"]
    assert [event.ok for event in ends] == [True, True]
    assert process.calls[0][0][:2] == ["officecli", "create"]
    assert process.calls[1][0][:2] == ["officecli", "set"]


def test_runtime_readonly_hides_office_write_tools(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_officecli_supported(monkeypatch)
    fake = ScriptedChatModel(script=[AIMessage(content="回答")])
    config = Config.model_validate(
        {
            "agent": {"approval": "readonly"},
            "memory": {"auto_recall": False, "auto_retain": False},
        }
    )
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    runtime = SessionRuntime(
        config=config,
        session=session,
        model_name="m",
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=None,
    )

    list(runtime.run_turn("你好"))

    bound = set(fake.bound_tool_names[-1])
    assert "office_create" not in bound
    assert "office_edit" not in bound
    assert {
        "office_view",
        "office_query",
        "office_validate",
        "office_render",
        "office_help",
    } <= bound
