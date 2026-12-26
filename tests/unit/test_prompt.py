from __future__ import annotations

from pathlib import Path

import pytest
from prompt_toolkit import PromptSession
from prompt_toolkit.application import Application
from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.data_structures import Size
from prompt_toolkit.document import Document
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.layout import Layout
from prompt_toolkit.layout.screen import Screen
from prompt_toolkit.output import DummyOutput
from prompt_toolkit.utils import get_cwidth

from jackagent.config import Config
from jackagent.core.runner import SessionRuntime
from jackagent.core.session import SessionStore
from jackagent.core.skills import Mode
from jackagent.tools.ask_user import non_interactive_ask
from jackagent.ui.prompt import (
    COMPLETION_COMMANDS,
    SLASH_COMMANDS,
    SlashCommandCompleter,
    create_prompt_session,
    format_help_text,
    make_status,
)
from tests.unit.fakes import ScriptedChatModel

COLUMNS = 80


def _make_runtime(cwd: Path) -> SessionRuntime:
    session = SessionStore().create(cwd=cwd, workspace_extra_dirs=[], model="deepseek-chat")
    fake = ScriptedChatModel(script=[])
    return SessionRuntime(
        config=Config(),
        session=session,
        model_name="deepseek-chat",
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=None,
    )


@pytest.fixture
def runtime(home_dir: Path, workdir: Path) -> SessionRuntime:
    return _make_runtime(workdir)


def _completions(completer: Completer, text: str) -> list[Completion]:
    document = Document(text, len(text))
    return list(completer.get_completions(document, CompleteEvent()))


def _prompt(runtime: SessionRuntime, keys: str, history_path: Path) -> str:
    with create_pipe_input() as pipe_input:
        session = create_prompt_session(
            runtime,
            history_path=history_path,
            input=pipe_input,
            output=DummyOutput(),
        )
        pipe_input.send_text(keys)
        return session.prompt()


class _SizedOutput(DummyOutput):
    def __init__(self, columns: int) -> None:
        super().__init__()
        self._columns = columns

    def get_size(self) -> Size:
        return Size(rows=24, columns=self._columns)


def _screen_rows(screen: Screen, columns: int) -> list[str]:
    return [
        "".join(screen.data_buffer[y][x].char for x in range(columns)).rstrip()
        for y in range(screen.height)
    ]


def _record_screens(monkeypatch: pytest.MonkeyPatch, session: PromptSession[str]) -> list[Screen]:
    renderer = session.app.renderer
    render = renderer.render
    screens: list[Screen] = []

    def spy(app: Application[str], layout: Layout, **kwargs: bool) -> None:
        render(app, layout, **kwargs)
        screen = renderer.last_rendered_screen
        if screen is not None:
            screens.append(screen)

    monkeypatch.setattr(renderer, "render", spy)
    return screens


def _first_screen(
    monkeypatch: pytest.MonkeyPatch,
    runtime: SessionRuntime,
    text: str,
    columns: int,
    history_path: Path,
) -> Screen:
    with create_pipe_input() as pipe_input:
        session = create_prompt_session(
            runtime,
            history_path=history_path,
            input=pipe_input,
            output=_SizedOutput(columns),
        )
        screens = _record_screens(monkeypatch, session)
        pipe_input.send_text("\r")
        assert session.prompt(default=text) == text
    return screens[0]


def _first_frame(
    monkeypatch: pytest.MonkeyPatch,
    runtime: SessionRuntime,
    text: str,
    columns: int,
    history_path: Path,
) -> list[str]:
    screen = _first_screen(monkeypatch, runtime, text, columns, history_path)
    return _screen_rows(screen, columns)


def _boxed(text: str, columns: int) -> str:
    return f"│{text}{' ' * (columns - 2 - get_cwidth(text))}│"


def _top_edge(columns: int) -> str:
    return "╭" + "─" * (columns - 2) + "╮"


def _bottom_edge(columns: int) -> str:
    return "╰" + "─" * (columns - 2) + "╯"


def test_completer_lists_slash_commands_with_metadata() -> None:
    completer = SlashCommandCompleter()
    completions = _completions(completer, "/")

    names = [completion.text for completion in completions]
    assert names == [command.name for command in COMPLETION_COMMANDS]
    assert all(completion.display_meta_text for completion in completions)
    assert all(completion.start_position == -1 for completion in completions)


def test_completer_filters_command_prefix() -> None:
    completer = SlashCommandCompleter()
    completions = _completions(completer, "/mo")

    assert [completion.text for completion in completions] == ["/model", "/mode"]
    assert all(completion.start_position == -3 for completion in completions)


def test_completer_completes_mode_values() -> None:
    completer = SlashCommandCompleter()

    all_modes = _completions(completer, "/mode ")
    assert [completion.text for completion in all_modes] == ["auto", "code", "office"]
    assert all(completion.start_position == 0 for completion in all_modes)

    filtered = _completions(completer, "/mode c")
    assert [completion.text for completion in filtered] == ["code"]
    assert filtered[0].start_position == -1


def test_completer_completes_model_keys_and_names(runtime: SessionRuntime) -> None:
    completer = SlashCommandCompleter(model_options=runtime.model_options)

    all_options = _completions(completer, "/model ")
    texts = [completion.text for completion in all_options]
    assert "deepseek" in texts
    assert "deepseek-chat" in texts
    assert "openai" in texts
    assert "gpt-4o-mini" in texts
    assert all(completion.start_position == 0 for completion in all_options)

    filtered = _completions(completer, "/model gpt")
    assert [completion.text for completion in filtered] == ["gpt-4o-mini"]
    assert filtered[0].start_position == -3


def test_completer_ignores_non_slash_and_multiline_input() -> None:
    completer = SlashCommandCompleter()
    assert _completions(completer, "hello") == []
    assert _completions(completer, "/mode code extra") == []
    assert _completions(completer, "/mode\n/") == []


def test_help_text_lists_every_command() -> None:
    help_text = format_help_text()
    for command in SLASH_COMMANDS:
        assert command.usage in help_text
        assert command.description in help_text
    assert "/quit" in help_text


def test_prompt_enter_submits_input(runtime: SessionRuntime, tmp_path: Path) -> None:
    assert _prompt(runtime, "hello\r", tmp_path / "history") == "hello"


def test_prompt_alt_enter_and_ctrl_j_insert_newline(
    runtime: SessionRuntime, tmp_path: Path
) -> None:
    assert _prompt(runtime, "line1\x1b\rline2\r", tmp_path / "h1") == "line1\nline2"
    assert _prompt(runtime, "line1\nline2\r", tmp_path / "h2") == "line1\nline2"


def test_prompt_backslash_enter_continues_line(runtime: SessionRuntime, tmp_path: Path) -> None:
    assert _prompt(runtime, "line1\\\rline2\r", tmp_path / "history") == "line1\nline2"


def test_prompt_ctrl_c_clears_input_then_exits_when_empty(
    runtime: SessionRuntime, tmp_path: Path
) -> None:
    assert _prompt(runtime, "draft\x03final\r", tmp_path / "history") == "final"
    with pytest.raises(KeyboardInterrupt):
        _prompt(runtime, "\x03", tmp_path / "history")


def test_prompt_history_recalls_previous_input(runtime: SessionRuntime, tmp_path: Path) -> None:
    history_path = tmp_path / "history"
    assert _prompt(runtime, "first question\r", history_path) == "first question"
    assert _prompt(runtime, "\x1b[A\r", history_path) == "first question"


def test_status_shows_model_mode_approval_session_and_cwd(runtime: SessionRuntime) -> None:
    status = make_status(runtime)
    runtime.set_mode(Mode.CODE)
    text = "".join(fragment[1] for fragment in status())
    meta = runtime.session.meta

    assert text.startswith(" deepseek-chat │ code │ ask │ ")
    assert f" │ {meta.id[:8]} │ " in text
    assert "模型 " not in text
    assert "模式 " not in text


def test_box_draws_status_input_and_hint_rows(
    runtime: SessionRuntime, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = _first_frame(monkeypatch, runtime, "hello", COLUMNS, tmp_path / "history")
    shown = [row for row in rows if row]
    top, status, gap, prompt, _, hint, bottom = shown

    assert rows[0] == "" and rows[len(shown) + 1] == ""
    assert top == _top_edge(COLUMNS)
    assert bottom == _bottom_edge(COLUMNS)
    assert status.startswith("│ deepseek-chat │ auto │ ask │ ") and status.endswith("│")
    assert gap == _boxed("", COLUMNS)
    assert prompt == _boxed(" ❯ hello", COLUMNS)
    assert hint.startswith("│  Enter 发送") and hint.endswith("│")
    assert "Alt+Enter 换行" in hint


def test_box_shows_placeholder_when_input_is_empty(
    runtime: SessionRuntime, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = _first_frame(monkeypatch, runtime, "", COLUMNS, tmp_path / "history")

    _, _, _, prompt, *_ = [row for row in rows if row]
    assert prompt == _boxed(' ❯ 试试 "帮我修一下这个 bug"', COLUMNS)


@pytest.mark.parametrize(
    ("text", "first_line", "second_line"),
    [
        ("line1\nline2", " ❯ line1", "   line2"),
        ("x" * 100, " ❯ " + "x" * 74, "   " + "x" * 26),
    ],
)
def test_box_draws_side_borders_on_every_input_line(
    runtime: SessionRuntime,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    text: str,
    first_line: str,
    second_line: str,
) -> None:
    rows = _first_frame(monkeypatch, runtime, text, COLUMNS, tmp_path / "history")
    *_, first, second, _, _, _ = [row for row in rows if row]

    assert first == _boxed(first_line, COLUMNS)
    assert second == _boxed(second_line, COLUMNS)


def test_box_clips_wide_rows_in_narrow_terminal(
    runtime: SessionRuntime, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    columns = 44
    rows = _first_frame(monkeypatch, runtime, "hello", columns, tmp_path / "history")
    shown = [row for row in rows if row]
    top, status, _, prompt, _, hint, bottom = shown

    assert all(get_cwidth(row) <= columns for row in shown)
    assert top == _top_edge(columns)
    assert bottom == _bottom_edge(columns)
    assert status.startswith("│ deepseek-chat │ auto │ ask │ ") and status.endswith("│")
    assert prompt == _boxed(" ❯ hello", columns)
    assert hint.startswith("│  Enter 发送") and hint.endswith("│")


@pytest.mark.parametrize(
    ("columns", "hint"),
    [
        (36, "│  Enter 发送 · Alt+Enter 换行 · … │"),
        (64, "│  Enter 发送 · Alt+Enter 换行 · / 命令 · Ctrl+C 清空 · Ctrl+… │"),
        (70, "│  Enter 发送 · Alt+Enter 换行 · / 命令 · Ctrl+C 清空 · Ctrl+R 历史  │"),
    ],
)
def test_box_ends_wide_hint_row_with_ellipsis(
    runtime: SessionRuntime,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    columns: int,
    hint: str,
) -> None:
    rows = _first_frame(monkeypatch, runtime, "hello", columns, tmp_path / "history")
    *_, shown_hint, bottom = [row for row in rows if row]

    assert shown_hint == hint
    assert get_cwidth(shown_hint) == columns
    assert bottom == _bottom_edge(columns)


def test_box_draws_ellipsis_in_the_style_of_the_clipped_text(
    runtime: SessionRuntime, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    columns = 64
    screen = _first_screen(monkeypatch, runtime, "hello", columns, tmp_path / "history")
    rows = _screen_rows(screen, columns)
    y = next(index for index, row in enumerate(rows) if "Enter 发送" in row)
    ellipsis = screen.data_buffer[y][columns - 3]
    clipped = screen.data_buffer[y][columns - 4]

    assert ellipsis.char == "…"
    assert ellipsis.style == clipped.style
    assert "box-hint" in ellipsis.style


def test_box_ends_wide_status_row_with_ellipsis(
    workdir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    deep = workdir / "名字非常非常长的用于状态行裁剪测试的目录" / "jackAgent-workspace-directory"
    deep.mkdir(parents=True)
    deep_runtime = _make_runtime(deep)
    columns = 81
    rows = _first_frame(monkeypatch, deep_runtime, "hello", columns, tmp_path / "history")
    _, status, *_ = [row for row in rows if row]
    session_id = deep_runtime.session.meta.id[:8]

    assert status == (
        f"│ deepseek-chat │ auto │ ask │ {session_id} │ …/名字非常非常长的用于状态行裁剪测试… │"
    )
    assert get_cwidth(status) == columns
