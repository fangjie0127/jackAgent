from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from jackagent.config import Config
from jackagent.core.runner import SessionRuntime
from jackagent.core.session import SessionStore, session_tmp_dir
from jackagent.tools import office as office_module
from jackagent.tools.ask_user import non_interactive_ask
from tests.unit.fakes import ScriptedChatModel

REAL_DETECT_OFFICECLI = office_module.detect_officecli
REAL_OFFICECLI_INFO = REAL_DETECT_OFFICECLI(())
if REAL_OFFICECLI_INFO is None or not REAL_OFFICECLI_INFO.supported:
    pytest.skip("需要可用的 officecli（>= 1.0.137）", allow_module_level=True)

OFFICECLI_ENV = {
    "OFFICECLI_RESIDENT_FLUSH": "each",
    "OFFICECLI_SKIP_UPDATE": "1",
}


def _real_officecli(*args: str) -> dict[str, Any]:
    env = {**os.environ, **OFFICECLI_ENV}
    completed = subprocess.run(
        ["officecli", *args, "--json"],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env=env,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout
    parsed: Any = json.loads(completed.stdout)
    assert isinstance(parsed, dict)
    assert parsed.get("success") is True, parsed
    return parsed


def _close_document(path: Path) -> None:
    _real_officecli("close", str(path))


def _runtime(
    workdir: Path,
    session: Any,
    fake: ScriptedChatModel,
    *,
    supports_vision: bool,
) -> SessionRuntime:
    config = Config.model_validate(
        {
            "model": {"supports_vision": supports_vision},
            "agent": {"approval": "auto"},
            "memory": {"auto_recall": False, "auto_retain": False},
        }
    )
    return SessionRuntime(
        config=config,
        session=session,
        model_name="m",
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=None,
    )


def _tool_call(name: str, args: dict[str, Any], call_id: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
    )


def _tool_results(events: list[Any]) -> list[tuple[str, dict[str, Any]]]:
    results: list[tuple[str, dict[str, Any]]] = []
    for event in events:
        if event.type != "tool_call_end":
            continue
        payload: Any = json.loads(event.text or "{}")
        assert isinstance(payload, dict)
        results.append((event.tool, payload))
    return results


def test_e2e_csv_to_three_slide_pptx_with_checks(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        office_module, "detect_officecli", lambda env_passthrough: REAL_OFFICECLI_INFO
    )
    (workdir / "sales.csv").write_text(
        "季度,销售额\nQ1,120\nQ2,150\nQ3,180\n",
        encoding="utf-8",
    )
    browser = office_module.detect_headless_browser()
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    render_path = session_tmp_dir(session.meta.id) / "render" / "slides.png"
    batch_commands = json.dumps(
        [
            {"command": "add", "parent": "/", "type": "slide", "props": {"title": "Q1 销售"}},
            {"command": "add", "parent": "/", "type": "slide", "props": {"title": "Q2 销售"}},
            {"command": "add", "parent": "/", "type": "slide", "props": {"title": "Q3 销售"}},
        ],
        ensure_ascii=False,
    )
    script = [
        _tool_call("office_create", {"path": "slides.pptx"}, "c1"),
        _tool_call(
            "office_edit",
            {"command": "batch", "args": ["slides.pptx", "--commands", batch_commands]},
            "c2",
        ),
        _tool_call("office_validate", {"path": "slides.pptx"}, "c3"),
        _tool_call("office_view", {"path": "slides.pptx", "mode": "outline"}, "c4"),
        _tool_call("office_view", {"path": "slides.pptx", "mode": "issues"}, "c5"),
        _tool_call("office_render", {"path": "slides.pptx", "format": "png"}, "c6"),
    ]
    if browser is not None:
        script.append(_tool_call("view_image", {"path": str(render_path)}, "c7"))
    script.append(AIMessage(content="已生成 3 页 PPT 并完成检查"))
    fake = ScriptedChatModel(script=script)
    runtime = _runtime(workdir, session, fake, supports_vision=True)
    try:
        events = list(runtime.run_turn("根据 sales.csv 生成 3 页 PPT 并检查版式"))
    finally:
        slides = workdir / "slides.pptx"
        if slides.is_file():
            _close_document(slides)

    results = _tool_results(events)
    tools_used = [name for name, _payload in results]
    expected_tools = [
        "office_create",
        "office_edit",
        "office_validate",
        "office_view",
        "office_view",
        "office_render",
    ]
    if browser is not None:
        expected_tools.append("view_image")
    assert tools_used == expected_tools
    assert all(payload.get("ok") is True for _name, payload in results)

    slides = workdir / "slides.pptx"
    assert slides.is_file()

    validate_payload = results[2][1]
    assert "Validation passed" in json.dumps(validate_payload["data"], ensure_ascii=False)
    outline_payload = results[3][1]
    outline_data = outline_payload["data"]["data"]
    assert outline_data["totalSlides"] == 3
    assert [slide["title"] for slide in outline_data["slides"]] == [
        "Q1 销售",
        "Q2 销售",
        "Q3 销售",
    ]
    issues_payload = results[4][1]
    assert "issues" in issues_payload["data"]["data"]

    render_payload = results[5][1]
    if browser is not None:
        assert render_payload["format"] == "png"
        assert render_payload["output_path"] == str(render_path.resolve())
        assert render_path.is_file()
        view_payload = results[6][1]
        assert view_payload["mime_type"] == "image/png"
        assert view_payload["bytes"] > 0
    else:
        assert render_payload["format"] == "html"
        assert render_payload["requested_format"] == "png"
        assert render_payload["degraded"] is True
        assert Path(render_payload["output_path"]).is_file()


def test_e2e_word_contract_to_xlsx_clauses(workdir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        office_module, "detect_officecli", lambda env_passthrough: REAL_OFFICECLI_INFO
    )
    contract = workdir / "contract.docx"
    _real_officecli("create", str(contract))
    contract_commands = json.dumps(
        [
            {
                "command": "add",
                "parent": "/",
                "type": "paragraph",
                "props": {"text": "第一条 合同金额为 100 万元"},
            },
            {
                "command": "add",
                "parent": "/",
                "type": "paragraph",
                "props": {"text": "第二条 交付日期为 2026-12-31"},
            },
        ],
        ensure_ascii=False,
    )
    _real_officecli("batch", str(contract), "--commands", contract_commands)
    _close_document(contract)

    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    add_sheet_commands = json.dumps(
        [{"command": "add", "parent": "/", "type": "sheet", "props": {"name": "关键条款"}}],
        ensure_ascii=False,
    )
    fill_cells_commands = json.dumps(
        [
            {"command": "set", "path": "/关键条款/A1", "props": {"value": "条款"}},
            {"command": "set", "path": "/关键条款/B1", "props": {"value": "内容"}},
            {"command": "set", "path": "/关键条款/A2", "props": {"value": "合同金额"}},
            {"command": "set", "path": "/关键条款/B2", "props": {"value": "100 万元"}},
            {"command": "set", "path": "/关键条款/A3", "props": {"value": "交付日期"}},
            {"command": "set", "path": "/关键条款/B3", "props": {"value": "2026-12-31"}},
        ],
        ensure_ascii=False,
    )
    fake = ScriptedChatModel(
        script=[
            _tool_call("office_view", {"path": "contract.docx", "mode": "text"}, "c1"),
            _tool_call("office_create", {"path": "clauses.xlsx"}, "c2"),
            _tool_call(
                "office_edit",
                {"command": "batch", "args": ["clauses.xlsx", "--commands", add_sheet_commands]},
                "c3",
            ),
            _tool_call(
                "office_edit",
                {"command": "batch", "args": ["clauses.xlsx", "--commands", fill_cells_commands]},
                "c4",
            ),
            _tool_call("office_validate", {"path": "clauses.xlsx"}, "c5"),
            _tool_call("office_view", {"path": "clauses.xlsx", "mode": "text"}, "c6"),
            AIMessage(content="已提取关键条款并生成 Excel"),
        ]
    )
    runtime = _runtime(workdir, session, fake, supports_vision=False)
    try:
        events = list(runtime.run_turn("读 contract.docx 提取关键条款生成 Excel"))
    finally:
        clauses = workdir / "clauses.xlsx"
        if clauses.is_file():
            _close_document(clauses)

    results = _tool_results(events)
    assert [name for name, _payload in results] == [
        "office_view",
        "office_create",
        "office_edit",
        "office_edit",
        "office_validate",
        "office_view",
    ]
    assert all(payload.get("ok") is True for _name, payload in results)

    clauses = workdir / "clauses.xlsx"
    assert clauses.is_file()
    contract_payload = results[0][1]
    contract_text = json.dumps(contract_payload["data"], ensure_ascii=False)
    assert "第一条 合同金额为 100 万元" in contract_text
    validate_payload = results[4][1]
    assert "Validation passed" in json.dumps(validate_payload["data"], ensure_ascii=False)
    xlsx_payload = results[5][1]
    xlsx_text = json.dumps(xlsx_payload["data"], ensure_ascii=False)
    assert "关键条款" in xlsx_text
    assert "合同金额" in xlsx_text
    assert "100 万元" in xlsx_text
    assert "2026-12-31" in xlsx_text
