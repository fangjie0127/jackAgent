from __future__ import annotations

import json

from jackagent.tools.ask_user import (
    NON_INTERACTIVE_ERROR,
    create_ask_user_tool,
    non_interactive_ask,
)


def test_create_ask_user_tool_invokes_callback() -> None:
    calls: list[tuple[str, list[str] | None]] = []

    def ask(question: str, options: list[str] | None) -> str:
        calls.append((question, options))
        return "选项 A"

    tool = create_ask_user_tool(ask)
    assert tool.name == "ask_user"
    result = tool.invoke({"question": "选哪个？", "options": ["A", "B"]})
    assert result == "选项 A"
    assert calls == [("选哪个？", ["A", "B"])]


def test_non_interactive_ask_returns_structured_error() -> None:
    tool = create_ask_user_tool(non_interactive_ask)
    result = tool.invoke({"question": "需要确认吗？"})
    data = json.loads(result)
    assert data == {"ok": False, "error": NON_INTERACTIVE_ERROR}
    assert NON_INTERACTIVE_ERROR == "当前为非交互模式，无法向用户提问"
