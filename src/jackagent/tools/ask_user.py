from __future__ import annotations

import json
from collections.abc import Callable

from langchain_core.tools import BaseTool, tool

NON_INTERACTIVE_ERROR = "当前为非交互模式，无法向用户提问"


def non_interactive_ask(question: str, options: list[str] | None = None) -> str:
    return json.dumps({"ok": False, "error": NON_INTERACTIVE_ERROR}, ensure_ascii=False)


def create_ask_user_tool(ask: Callable[[str, list[str] | None], str]) -> BaseTool:
    @tool("ask_user")
    def ask_user(question: str, options: list[str] | None = None) -> str:
        """向用户提出澄清问题并等待回答。信息不足、存在多种合理做法或需要用户确认时使用。

        Args:
            question: 要向用户提出的问题。
            options: 可选的候选项列表。
        """
        return ask(question, options)

    return ask_user
