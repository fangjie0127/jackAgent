from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from prompt_toolkit import PromptSession
from prompt_toolkit.application.current import get_app
from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.document import Document
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.history import FileHistory
from prompt_toolkit.input import Input
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.output import Output
from prompt_toolkit.styles import Style

from jackagent.config import GLOBAL_CONFIG_DIR, ModelOption
from jackagent.core.runner import SessionRuntime
from jackagent.core.skills import Mode

InputFn = Callable[[str], str | None]

HISTORY_FILE_NAME = "history"
MAX_CWD_LENGTH = 32


@dataclass(frozen=True)
class SlashCommand:
    name: str
    usage: str
    description: str


SLASH_COMMANDS: tuple[SlashCommand, ...] = (
    SlashCommand("/help", "/help", "显示本帮助"),
    SlashCommand(
        "/model", "/model [编号|名称]", "列出可选模型，或临时切换当前会话模型（不写回配置）"
    ),
    SlashCommand(
        "/mode",
        "/mode [mode]",
        "查看或切换模式：auto | code | office（只选择 Skill 提示词，不改变可用工具）",
    ),
    SlashCommand("/tools", "/tools", "列出工具分组、风险等级与启用状态"),
    SlashCommand("/sessions", "/sessions [id]", "列出当前 Workspace 的会话，或切换到指定会话"),
    SlashCommand("/clear", "/clear", "结束当前会话并开始新会话（旧会话保留）"),
    SlashCommand("/compact", "/compact", "压缩早期对话并生成摘要"),
    SlashCommand("/exit", "/exit", "退出（/quit 等价）"),
)

COMPLETION_COMMANDS: tuple[SlashCommand, ...] = (
    *SLASH_COMMANDS,
    SlashCommand("/quit", "/quit", "退出（/exit 等价）"),
)

MODE_COMPLETIONS: tuple[tuple[str, str], ...] = (
    (Mode.AUTO.value, "自动选择 Skill"),
    (Mode.CODE.value, "编码模式 Skill"),
    (Mode.OFFICE.value, "办公模式 Skill"),
)

PROMPT_STYLES: dict[Mode, str] = {
    Mode.AUTO: "class:prompt-auto",
    Mode.CODE: "class:prompt-code",
    Mode.OFFICE: "class:prompt-office",
}

TOOLBAR_MODE_STYLES: dict[Mode, str] = {
    Mode.AUTO: "toolbar-auto",
    Mode.CODE: "toolbar-code",
    Mode.OFFICE: "toolbar-office",
}

PROMPT_STYLE = Style.from_dict(
    {
        "prompt-rule": "fg:#4e4e4e",
        "prompt-continuation": "fg:#4e4e4e",
        "prompt-auto": "fg:#5f87ff bold",
        "prompt-code": "fg:#5faf5f bold",
        "prompt-office": "fg:#d7af5f bold",
        "bottom-toolbar": "bg:#262626",
        "bottom-toolbar.text": "fg:#d0d0d0",
        "toolbar-model": "fg:#e4e4e4 bold",
        "toolbar-value": "fg:#b0b0b0",
        "toolbar-sep": "fg:#4e4e4e",
        "toolbar-auto": "fg:#5f87ff",
        "toolbar-code": "fg:#5faf5f",
        "toolbar-office": "fg:#d7af5f",
        "toolbar-hint": "fg:#6c6c6c",
        "completion-menu.completion": "bg:#1c1c1c fg:#bcbcbc",
        "completion-menu.completion.current": "bg:#5f87ff fg:#ffffff",
        "completion-menu.meta.completion": "bg:#1c1c1c fg:#8a8a8a",
        "completion-menu.meta.completion.current": "bg:#5f87ff fg:#ffffff",
    }
)

_TOOLBAR_HINT = "Enter 发送 · Alt+Enter 换行 · / 命令 · Ctrl+C 清空 · Ctrl+R 历史"


def format_help_text() -> str:
    width = max(len(command.usage) for command in SLASH_COMMANDS)
    lines = ["可用命令："]
    for command in SLASH_COMMANDS:
        lines.append(f"{command.usage.ljust(width)}  {command.description}")
    lines.extend(
        [
            "",
            "输入提示：Enter 发送，Alt+Enter 换行，行尾 \\ + Enter 续行，/ 触发命令补全。",
            "直接输入内容并回车即可开始对话。",
        ]
    )
    return "\n".join(lines)


HELP_TEXT = format_help_text()


class SlashCommandCompleter(Completer):
    def __init__(
        self,
        commands: Sequence[SlashCommand] = COMPLETION_COMMANDS,
        *,
        model_options: Callable[[], Sequence[ModelOption]] | None = None,
    ) -> None:
        self._commands = commands
        self._model_options = model_options

    def get_completions(
        self, document: Document, complete_event: CompleteEvent
    ) -> Iterable[Completion]:
        text = document.text_before_cursor
        if not text.startswith("/") or "\n" in text:
            return
        if " " in text:
            name, _, argument = text.partition(" ")
            if name == "/mode":
                yield from self._mode_completions(argument)
            elif name == "/model":
                yield from self._model_completions(argument)
            return
        for command in self._commands:
            if command.name.startswith(text):
                yield Completion(
                    command.name,
                    start_position=-len(text),
                    display=command.name,
                    display_meta=command.description,
                )

    def _mode_completions(self, argument: str) -> Iterable[Completion]:
        for value, description in MODE_COMPLETIONS:
            if value.startswith(argument):
                yield Completion(
                    value,
                    start_position=-len(argument),
                    display=value,
                    display_meta=description,
                )

    def _model_completions(self, argument: str) -> Iterable[Completion]:
        if self._model_options is None:
            return
        seen: set[str] = set()
        for option in self._model_options():
            model_name = option.model_config.name
            entries = (
                (option.key, f"{model_name} · {option.source_label}"),
                (model_name, f"provider {option.key} · {option.source_label}"),
            )
            for value, meta in entries:
                if not value or value in seen or not value.startswith(argument):
                    continue
                seen.add(value)
                yield Completion(
                    value,
                    start_position=-len(argument),
                    display=value,
                    display_meta=meta,
                )


def build_key_bindings() -> KeyBindings:
    bindings = KeyBindings()

    @bindings.add("enter")
    def submit_or_complete(event: KeyPressEvent) -> None:
        buffer = event.current_buffer
        state = buffer.complete_state
        if state is not None:
            completion = state.current_completion
            if completion is not None and not _is_exact_completion(
                completion, buffer.document.text_before_cursor
            ):
                buffer.apply_completion(completion)
                return
            buffer.complete_state = None
        if buffer.document.text_before_cursor.endswith("\\"):
            buffer.delete_before_cursor(1)
            buffer.insert_text("\n")
            return
        buffer.validate_and_handle()

    @bindings.add("escape", "enter")
    def insert_newline(event: KeyPressEvent) -> None:
        event.current_buffer.insert_text("\n")

    @bindings.add("c-j")
    def insert_newline_ctrl_j(event: KeyPressEvent) -> None:
        event.current_buffer.insert_text("\n")

    @bindings.add("c-c")
    def clear_or_exit(event: KeyPressEvent) -> None:
        buffer = event.current_buffer
        if buffer.text:
            buffer.reset()
            return
        event.app.exit(exception=KeyboardInterrupt)

    return bindings


def make_prompt(runtime: SessionRuntime) -> Callable[[], StyleAndTextTuples]:
    def prompt() -> StyleAndTextTuples:
        width = max(1, get_app().output.get_size().columns)
        style = PROMPT_STYLES[runtime.mode]
        return [
            ("class:prompt-rule", "─" * width + "\n"),
            (style, "❯ "),
        ]

    return prompt


def make_toolbar(runtime: SessionRuntime) -> Callable[[], StyleAndTextTuples]:
    def toolbar() -> StyleAndTextTuples:
        meta = runtime.session.meta
        items: tuple[tuple[str, str], ...] = (
            ("toolbar-model", runtime.model_name),
            ("toolbar-sep", " │ "),
            (TOOLBAR_MODE_STYLES[runtime.mode], runtime.mode.value),
            ("toolbar-sep", " │ "),
            ("toolbar-value", runtime.approval_policy.value),
            ("toolbar-sep", " │ "),
            ("toolbar-value", meta.id[:8]),
            ("toolbar-sep", " │ "),
            ("toolbar-value", _format_cwd(meta.cwd)),
        )
        fragments: StyleAndTextTuples = [("class:toolbar-value", " ")]
        fragments.extend((f"class:{style}", text) for style, text in items)
        fragments.append(("class:toolbar-hint", f"\n {_TOOLBAR_HINT}"))
        return fragments

    return toolbar


def create_prompt_session(
    runtime: SessionRuntime,
    *,
    history_path: Path | None = None,
    input: Input | None = None,
    output: Output | None = None,
) -> PromptSession[str]:
    path = default_history_path() if history_path is None else history_path
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
    return PromptSession(
        message=make_prompt(runtime),
        history=FileHistory(str(path)),
        completer=SlashCommandCompleter(model_options=runtime.model_options),
        complete_while_typing=True,
        multiline=True,
        prompt_continuation=_continuation,
        bottom_toolbar=make_toolbar(runtime),
        key_bindings=build_key_bindings(),
        style=PROMPT_STYLE,
        reserve_space_for_menu=8,
        input=input,
        output=output,
    )


def make_prompt_input(runtime: SessionRuntime) -> InputFn:
    session = create_prompt_session(runtime)

    def prompt_input(_prompt: str) -> str | None:
        try:
            return session.prompt()
        except (EOFError, KeyboardInterrupt):
            return None

    return prompt_input


def default_history_path() -> Path:
    return Path.home() / GLOBAL_CONFIG_DIR / HISTORY_FILE_NAME


def _continuation(prompt_width: int, line_number: int, wrap_count: int) -> StyleAndTextTuples:
    return [("class:prompt-continuation", " " * max(2, prompt_width))]


def _is_exact_completion(completion: Completion, text_before_cursor: str) -> bool:
    start = len(text_before_cursor) + completion.start_position
    return start >= 0 and text_before_cursor[start:] == completion.text


def _format_cwd(cwd: str) -> str:
    path = Path(cwd)
    home = Path.home()
    if path == home:
        display = "~"
    else:
        try:
            display = "~/" + path.relative_to(home).as_posix()
        except ValueError:
            display = path.as_posix()
    if len(display) <= MAX_CWD_LENGTH:
        return display
    return "…/" + "/".join(path.parts[-2:])
