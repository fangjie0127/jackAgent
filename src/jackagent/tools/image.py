from __future__ import annotations

import base64
import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, cast

from langchain_core.messages import ToolMessage
from langchain_core.messages.content import create_image_block
from langchain_core.tools import BaseTool, InjectedToolCallId, tool

from jackagent.security.paths import WorkspaceBoundary, WorkspaceBoundaryError

IMAGE_MIME_TYPES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
}


@dataclass(frozen=True)
class ImageSettings:
    boundary: WorkspaceBoundary


def create_image_tools(settings: ImageSettings) -> list[BaseTool]:
    @tool("view_image")
    def view_image(
        path: str,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> ToolMessage:
        """查看本地图片（png/jpg/jpeg/webp/gif/bmp），用于视觉检查渲染结果。"""
        call_id = tool_call_id or uuid.uuid4().hex
        result = _resolve_image(settings, path)
        if isinstance(result, dict):
            return _error_message(result, call_id)
        resolved, mime_type = result
        try:
            data = resolved.read_bytes()
        except OSError as exc:
            payload = _error_payload(
                "无法读取图片",
                "read_failed",
                "确认图片文件可读且未损坏",
                reason=f"{type(exc).__name__}: {exc}"[:200],
            )
            return _error_message(payload, call_id)
        summary = {
            "ok": True,
            "path": str(resolved),
            "mime_type": mime_type,
            "bytes": len(data),
        }
        image_block = create_image_block(
            base64=base64.b64encode(data).decode("ascii"),
            mime_type=mime_type,
        )
        content: list[str | dict[Any, Any]] = [
            {"type": "text", "text": json.dumps(summary, ensure_ascii=False)},
            cast(dict[Any, Any], image_block),
        ]
        return ToolMessage(
            content=content,
            name="view_image",
            tool_call_id=call_id,
            status="success",
        )

    return [view_image]


def _resolve_image(
    settings: ImageSettings,
    raw: object,
) -> tuple[Path, str] | dict[str, Any]:
    if not isinstance(raw, str) or not raw.strip():
        return _error_payload("路径参数无效", "invalid_value", "请传入允许目录内的非空图片路径")
    try:
        resolved = settings.boundary.resolve_readable(raw)
    except WorkspaceBoundaryError as exc:
        return _error_payload(
            "工具调用被拒绝",
            "path_outside_workspace",
            "只能读取工作区允许目录内的图片",
            reason=str(exc),
            allowed_dirs=list(settings.boundary.allowed_dirs),
        )
    if not resolved.is_file():
        return _error_payload("文件不存在", "file_not_found", f"确认文件路径是否存在：{raw}")
    mime_type = IMAGE_MIME_TYPES.get(resolved.suffix.lower())
    if mime_type is None:
        return _error_payload(
            "不支持的文件类型",
            "unsupported_type",
            "支持 png、jpg、jpeg、webp、gif、bmp 图片",
        )
    return resolved, mime_type


def _error_message(payload: dict[str, Any], call_id: str) -> ToolMessage:
    return ToolMessage(
        content=json.dumps(payload, ensure_ascii=False),
        name="view_image",
        tool_call_id=call_id,
        status="error",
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
