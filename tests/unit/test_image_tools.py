from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import BaseTool

from jackagent.config import Config
from jackagent.core.runner import SessionRuntime
from jackagent.core.session import SessionStore, session_tmp_dir
from jackagent.security.paths import WorkspaceBoundary
from jackagent.tools.ask_user import non_interactive_ask
from jackagent.tools.image import ImageSettings, create_image_tools
from tests.unit.fakes import ScriptedChatModel

SESSION_ID = "20260101-000000-abcdef"
PNG_BYTES = b"\x89PNG\r\n\x1a\nfakepng"


def _tools(workdir: Path) -> dict[str, BaseTool]:
    boundary = WorkspaceBoundary.from_paths(
        workdir,
        readonly_dirs=(session_tmp_dir(SESSION_ID),),
    )
    settings = ImageSettings(boundary=boundary)
    return {tool.name: tool for tool in create_image_tools(settings)}


def _call_tool(tool: BaseTool, args: dict[str, Any], call_id: str = "call_1") -> ToolMessage:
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


def _error_payload(message: ToolMessage) -> dict[str, Any]:
    assert isinstance(message.content, str)
    parsed: Any = json.loads(message.content)
    assert isinstance(parsed, dict)
    return parsed


def test_view_image_returns_text_summary_and_image_block(workdir: Path) -> None:
    image = workdir / "preview.png"
    image.write_bytes(PNG_BYTES)
    tools = _tools(workdir)

    message = _call_tool(tools["view_image"], {"path": "preview.png"})

    assert message.name == "view_image"
    assert message.tool_call_id == "call_1"
    assert message.status == "success"
    assert isinstance(message.content, list)
    assert len(message.content) == 2
    text_block = message.content[0]
    assert isinstance(text_block, dict)
    assert text_block["type"] == "text"
    summary = json.loads(text_block["text"])
    assert summary == {
        "ok": True,
        "path": str(image.resolve()),
        "mime_type": "image/png",
        "bytes": len(PNG_BYTES),
    }
    image_block = message.content[1]
    assert isinstance(image_block, dict)
    assert image_block["type"] == "image"
    assert image_block["mime_type"] == "image/png"
    assert image_block["base64"] == base64.b64encode(PNG_BYTES).decode("ascii")


@pytest.mark.parametrize(
    ("name", "mime_type"),
    [
        ("photo.jpg", "image/jpeg"),
        ("photo.jpeg", "image/jpeg"),
        ("anim.gif", "image/gif"),
        ("pic.webp", "image/webp"),
        ("scan.bmp", "image/bmp"),
    ],
)
def test_view_image_maps_mime_types(workdir: Path, name: str, mime_type: str) -> None:
    (workdir / name).write_bytes(b"data")
    tools = _tools(workdir)

    message = _call_tool(tools["view_image"], {"path": name})

    assert message.status == "success"
    assert isinstance(message.content, list)
    image_block = message.content[1]
    assert isinstance(image_block, dict)
    assert image_block["mime_type"] == mime_type


def test_view_image_allows_image_in_readonly_session_tmp_dir(workdir: Path) -> None:
    render_dir = session_tmp_dir(SESSION_ID) / "render"
    render_dir.mkdir(parents=True)
    image = render_dir / "slide.png"
    image.write_bytes(PNG_BYTES)
    tools = _tools(workdir)

    message = _call_tool(tools["view_image"], {"path": str(image)})

    assert message.status == "success"
    content = message.content
    assert isinstance(content, list)
    text_block = content[0]
    assert isinstance(text_block, dict)
    summary = json.loads(str(text_block["text"]))
    assert summary["path"] == str(image.resolve())


def test_view_image_rejects_outside_workspace_without_reading(
    tmp_path: Path, workdir: Path
) -> None:
    outside = tmp_path / "secret.png"
    outside.write_bytes(PNG_BYTES)
    tools = _tools(workdir)

    message = _call_tool(tools["view_image"], {"path": str(outside)})

    assert message.status == "error"
    payload = _error_payload(message)
    assert payload["ok"] is False
    assert payload["code"] == "path_outside_workspace"
    assert payload["suggestion"] == "只能读取工作区允许目录内的图片"
    assert "路径越界" in payload["reason"]
    assert str(workdir.resolve()) in payload["allowed_dirs"]
    assert base64.b64encode(PNG_BYTES).decode("ascii") not in str(message.content)


def test_view_image_rejects_missing_empty_and_unsupported_paths(workdir: Path) -> None:
    (workdir / "notes.txt").write_text("text", encoding="utf-8")
    tools = _tools(workdir)

    missing = _call_tool(tools["view_image"], {"path": "missing.png"})
    empty = _call_tool(tools["view_image"], {"path": "  "})
    unsupported = _call_tool(tools["view_image"], {"path": "notes.txt"})

    for message in (missing, empty, unsupported):
        assert message.status == "error"
        assert isinstance(message.content, str)
        assert "base64" not in message.content
    assert _error_payload(missing)["code"] == "file_not_found"
    assert _error_payload(empty)["code"] == "invalid_value"
    unsupported_payload = _error_payload(unsupported)
    assert unsupported_payload["code"] == "unsupported_type"
    assert "png" in unsupported_payload["suggestion"]


def test_view_image_returns_read_failed_on_os_error(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    image = workdir / "broken.png"
    image.write_bytes(PNG_BYTES)
    tools = _tools(workdir)

    def fail_read(self: Path) -> bytes:
        raise OSError("permission denied")

    monkeypatch.setattr(Path, "read_bytes", fail_read)

    message = _call_tool(tools["view_image"], {"path": "broken.png"})

    assert message.status == "error"
    payload = _error_payload(message)
    assert payload["code"] == "read_failed"
    assert "permission denied" in payload["reason"]


def _runtime(
    workdir: Path,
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
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    return SessionRuntime(
        config=config,
        session=session,
        model_name="m",
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=None,
    )


def test_runtime_binds_view_image_only_when_supports_vision(workdir: Path) -> None:
    enabled_fake = ScriptedChatModel(script=[AIMessage(content="回答")])
    enabled_runtime = _runtime(workdir, enabled_fake, supports_vision=True)
    list(enabled_runtime.run_turn("你好"))
    assert "view_image" in enabled_fake.bound_tool_names[-1]

    disabled_fake = ScriptedChatModel(script=[AIMessage(content="回答")])
    disabled_runtime = _runtime(workdir, disabled_fake, supports_vision=False)
    list(disabled_runtime.run_turn("你好"))
    assert "view_image" not in disabled_fake.bound_tool_names[-1]


def test_runtime_view_image_call_returns_image_block_to_model(workdir: Path) -> None:
    image = workdir / "slide.png"
    image.write_bytes(PNG_BYTES)
    fake = ScriptedChatModel(
        script=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "view_image",
                        "args": {"path": "slide.png"},
                        "id": "c1",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content="版式正常"),
        ]
    )
    runtime = _runtime(workdir, fake, supports_vision=True)

    events = list(runtime.run_turn("检查版式"))

    ends = [event for event in events if event.type == "tool_call_end"]
    assert len(ends) == 1
    assert ends[0].ok is True
    second_call = fake.seen_messages[-1]
    tool_messages = [message for message in second_call if isinstance(message, ToolMessage)]
    assert len(tool_messages) == 1
    content = tool_messages[0].content
    assert isinstance(content, list)
    image_block = next(
        block for block in content if isinstance(block, dict) and block.get("type") == "image"
    )
    assert image_block["mime_type"] == "image/png"
    assert image_block["base64"] == base64.b64encode(PNG_BYTES).decode("ascii")
