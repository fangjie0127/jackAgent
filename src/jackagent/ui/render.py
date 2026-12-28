from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from typing import Any, Protocol

from rich.console import Console
from rich.live import Live
from rich.markdown import Markdown

from jackagent.core.events import Event


class Renderer(Protocol):
    def on_event(self, event: Event) -> None: ...

    def human(self, text: str) -> None: ...

    def error(self, text: str) -> None: ...


class TextRenderer:
    def __init__(self) -> None:
        self._out = Console()
        self._err = Console(stderr=True)
        self._live: Live | None = None
        self._buffer: list[str] = []

    def on_event(self, event: Event) -> None:
        if event.type == "text_delta":
            self._append_text(event.text or "")
        elif event.type == "tool_call_start":
            self._finish_text()
            self._print_tool_call_start(event)
        elif event.type == "tool_call_end":
            self._finish_text()
            self._print_tool_call_end(event)
        elif event.type == "turn_end":
            self._finish_text()
        elif event.type == "error":
            self._finish_text()
            self.error(event.message or "未知错误")
        elif event.type == "memory_warning":
            self._finish_text()
            self._out.print(
                f"警告：长期记忆降级 [{event.code}] {event.message}",
                style="yellow",
                markup=False,
                highlight=False,
                soft_wrap=True,
            )

    def human(self, text: str) -> None:
        self._finish_text()
        self._out.print(text, markup=False, highlight=False, soft_wrap=True)

    def error(self, text: str) -> None:
        self._finish_text()
        self._err.print(
            f"错误：{text}",
            style="bold red",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )

    def _append_text(self, text: str) -> None:
        if not text:
            return
        self._buffer.append(text)
        if self._out.is_terminal:
            rendered = Markdown("".join(self._buffer))
            if self._live is None:
                self._live = Live(rendered, console=self._out, refresh_per_second=8)
                self._live.start()
            else:
                self._live.update(rendered)
        else:
            self._out.print(text, end="", markup=False, highlight=False, soft_wrap=True)

    def _finish_text(self) -> None:
        if self._live is not None:
            self._live.stop()
            self._live = None
            self._out.print()
        elif self._buffer:
            self._out.print()
        self._buffer.clear()

    def _print_tool_call_start(self, event: Event) -> None:
        detail = json.dumps(event.args or {}, ensure_ascii=False, sort_keys=True)
        self._out.print(
            f"→ {_agent_prefix(event)}工具调用 {event.tool} {detail}",
            style="cyan",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )
        if event.tool == "write_todos":
            self._print_todo_progress(event.args or {})

    def _print_todo_progress(self, args: dict[str, Any]) -> None:
        raw = args.get("todos")
        if not isinstance(raw, list):
            return
        items: list[tuple[str, str]] = []
        for entry in raw:
            if not isinstance(entry, Mapping):
                continue
            content = entry.get("content")
            status = entry.get("status")
            text = content if isinstance(content, str) else str(content or "")
            items.append((text, status if isinstance(status, str) else ""))
        if not items:
            return
        done = sum(1 for _, status in items if status == "completed")
        self._out.print(
            f"任务进度：{done}/{len(items)}",
            style="cyan",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )
        for content, status in items:
            label = _TODO_STATUS_LABELS.get(status, "待办")
            self._out.print(
                f"[{label}] {content}",
                markup=False,
                highlight=False,
                soft_wrap=True,
            )

    def _print_tool_call_end(self, event: Event) -> None:
        status = "成功" if event.ok else "失败"
        duration = "" if event.duration_ms is None else f" · {event.duration_ms}ms"
        style = "green" if event.ok else "red"
        self._out.print(
            f"← {_agent_prefix(event)}工具结果 {event.tool} {status}{duration}",
            style=style,
            markup=False,
            highlight=False,
            soft_wrap=True,
        )
        if not event.ok and event.text:
            self._out.print(event.text, style="red", markup=False, highlight=False, soft_wrap=True)


class JsonRenderer:
    def on_event(self, event: Event) -> None:
        sys.stdout.write(json.dumps(event.to_dict(), ensure_ascii=False) + "\n")
        sys.stdout.flush()
        if event.type == "error":
            self.error(event.message or "未知错误")

    def human(self, text: str) -> None:
        _write_stderr(text)

    def error(self, text: str) -> None:
        _write_stderr(f"错误：{text}")


_TODO_STATUS_LABELS = {
    "completed": "完成",
    "in_progress": "进行中",
    "pending": "待办",
}


def _agent_prefix(event: Event) -> str:
    return f"[{event.agent}] " if event.agent else ""


def _write_stderr(text: str) -> None:
    sys.stderr.write(text + "\n")
    sys.stderr.flush()
