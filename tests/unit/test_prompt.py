from __future__ import annotations

from pathlib import Path

import pytest
from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.document import Document
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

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
    make_toolbar,
)
from tests.unit.fakes import ScriptedChatModel


@pytest.fixture
def runtime(home_dir: Path, workdir: Path) -> SessionRuntime:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="deepseek-chat")
    fake = ScriptedChatModel(script=[])
    return SessionRuntime(
        config=Config(),
        session=session,
        model_name="deepseek-chat",
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=None,
    )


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


def test_toolbar_shows_model_mode_approval_session_and_cwd(runtime: SessionRuntime) -> None:
    runtime.set_mode(Mode.CODE)
    toolbar = "".join(fragment[1] for fragment in make_toolbar(runtime)())
    meta = runtime.session.meta

    assert toolbar.startswith(" deepseek-chat │ code │ ask │ ")
    assert f" │ {meta.id[:8]} │ " in toolbar
    assert "Alt+Enter 换行" in toolbar
    assert "模型 " not in toolbar
    assert "模式 " not in toolbar
