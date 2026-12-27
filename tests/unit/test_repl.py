from __future__ import annotations

import io
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage

from jackagent import __version__
from jackagent.config import Config, ModelConfig, ModelProfile
from jackagent.core.runner import SessionRuntime
from jackagent.core.session import Session, SessionStore, UserMessageRecord
from jackagent.security.trust import ProjectTrust, TrustStatus
from jackagent.tools.ask_user import non_interactive_ask
from jackagent.ui.render import JsonRenderer, TextRenderer
from jackagent.ui.repl import InputFn, run_repl
from tests.unit.fakes import ScriptedChatModel


def _input_fn(lines: list[str]) -> InputFn:
    remaining = list(lines)

    def read(prompt: str) -> str | None:
        if not remaining:
            return None
        return remaining.pop(0)

    return read


def _runtime_for(
    session: Session,
    fake: ScriptedChatModel,
    *,
    created: list[str] | None = None,
    model_name: str | None = None,
    config: Config | None = None,
    model_builder: Callable[[ModelConfig, str], BaseChatModel] | None = None,
) -> SessionRuntime:
    name = session.meta.model if model_name is None else model_name

    def factory(model: str) -> BaseChatModel:
        if created is not None:
            created.append(model)
        return fake

    return SessionRuntime(
        config=Config() if config is None else config,
        session=session,
        model_name=name,
        model_factory=factory,
        ask=non_interactive_ask,
        memory=None,
        model_builder=model_builder,
    )


def test_repl_commands_help_model_sessions_and_exit(
    home_dir: Path, workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="deepseek-chat")
    created: list[str] = []
    fake = ScriptedChatModel(script=[])
    runtime = _runtime_for(session, fake, created=created)
    renderer = TextRenderer()

    run_repl(
        runtime,
        renderer,
        _input_fn(["/help", "/model", "", "/model other-model", "/sessions", "/exit"]),
        project_trust=None,
    )

    captured = capsys.readouterr()
    assert "jackAgent 交互式会话" in captured.out
    assert "/help" in captured.out
    assert "/tools" in captured.out
    assert "/sessions" in captured.out
    assert "/clear" in captured.out
    assert "当前模型：deepseek-chat" in captured.out
    assert "可选模型：" in captured.out
    assert "已切换到模型 other-model" in captured.out
    assert f"* {session.meta.id}" in captured.out
    assert runtime.model_name == "other-model"
    assert runtime.model_config.name == "other-model"
    assert created == ["deepseek-chat", "other-model"]
    assert captured.err == ""


def test_repl_model_selection_list_switches_provider_and_profile(
    home_dir: Path, workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = Config(
        model=ModelConfig(
            provider="deepseek",
            profiles={
                "my-llm": ModelProfile(
                    adapter="openai",
                    name="my-model",
                    base_url="http://localhost:8000/v1",
                )
            },
        )
    )
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="deepseek-chat")
    built: list[tuple[str, str]] = []
    fake = ScriptedChatModel(script=[])

    def builder(model_config: ModelConfig, name: str) -> BaseChatModel:
        built.append((model_config.provider, name))
        return fake

    runtime = _runtime_for(session, fake, config=config, model_builder=builder)
    lines = [
        "/model",
        "2",
        "/model my-llm",
        "/model",
        "99",
        "/model",
        "",
        "/model custom-name",
        "/model",
        "",
        "/exit",
    ]

    run_repl(runtime, TextRenderer(), _input_fn(lines), project_trust=None)

    captured = capsys.readouterr()
    assert "1. deepseek" in captured.out
    assert "my-llm" in captured.out
    assert "内置预设" in captured.out
    assert "自定义 profile" in captured.out
    assert "已切换到模型 gpt-4o-mini（provider openai" in captured.out
    assert "已切换到模型 my-model（provider my-llm" in captured.out
    assert "已切换到模型 custom-name" in captured.out
    assert "当前模型：custom-name（provider my-llm）" in captured.out
    assert "无效的模型编号：99" in captured.err
    assert runtime.model_config.provider == "my-llm"
    assert runtime.model_config.name == "custom-name"
    assert runtime.model_name == "custom-name"
    assert ("openai", "gpt-4o-mini") in built
    assert ("my-llm", "my-model") in built
    assert ("my-llm", "custom-name") in built


def test_repl_model_list_non_interactive_does_not_consume_next_line(
    home_dir: Path,
    workdir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="deepseek-chat")
    runtime = _runtime_for(session, ScriptedChatModel(script=[]))
    monkeypatch.setattr(sys, "stdin", io.StringIO("/model\n/exit\n"))

    run_repl(runtime, TextRenderer(), use_prompt_toolkit=False, project_trust=None)

    captured = capsys.readouterr()
    assert "可选模型：" in captured.out
    assert "使用 /model <编号|名称> 切换模型。" in captured.out
    assert runtime.model_name == "deepseek-chat"


def test_repl_startup_banner_shows_logo_and_context(
    home_dir: Path, workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="deepseek-chat")
    runtime = _runtime_for(session, ScriptedChatModel(script=[]))

    run_repl(runtime, TextRenderer(), _input_fn(["/exit"]), project_trust=None)

    captured = capsys.readouterr()
    assert "██████╗" in captured.out
    assert f"jackAgent 交互式会话 · v{__version__}" in captured.out
    assert "模型 deepseek-chat" in captured.out
    assert "模式 auto" in captured.out
    assert "审批 ask" in captured.out
    assert f"会话 {session.meta.id[:8]}" in captured.out
    assert f"工作区 {workdir}" in captured.out
    assert "项目配置 没有项目配置" in captured.out
    assert "输入 /help 查看命令，/exit 退出" in captured.out
    assert captured.err == ""


def test_repl_tools_lists_groups_risk_and_enabled_state(
    home_dir: Path, workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="deepseek-chat")
    runtime = _runtime_for(session, ScriptedChatModel(script=[]))
    run_repl(runtime, TextRenderer(), _input_fn(["/tools", "/exit"]), project_trust=None)

    captured = capsys.readouterr()
    read_line = next(line for line in captured.out.splitlines() if "read_file" in line)
    assert "fs" in read_line
    assert "readonly" in read_line
    assert "启用" in read_line
    assert "未启用" not in read_line
    recall_line = next(line for line in captured.out.splitlines() if "hindsight_recall" in line)
    assert "memory" in recall_line
    assert "未启用" in recall_line
    assert captured.err == ""


@pytest.mark.parametrize(
    ("status", "label"),
    [
        (None, "没有项目配置"),
        (TrustStatus.UNTRUSTED, "未信任"),
        (TrustStatus.CHANGED, "已变化"),
        (TrustStatus.TRUSTED, "已信任"),
        (TrustStatus.THIS_RUN, "仅本次"),
    ],
)
def test_repl_banner_shows_approval_policy_and_project_config_status_once(
    home_dir: Path,
    workdir: Path,
    capsys: pytest.CaptureFixture[str],
    status: TrustStatus | None,
    label: str,
) -> None:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    runtime = _runtime_for(session, ScriptedChatModel(script=[]))
    path = workdir / ".jackagent" / "config.toml"
    trust = None if status is None else ProjectTrust(path, status)
    expected = f"  项目配置 {label}"
    if trust is not None:
        expected += f"（{path}）"

    run_repl(runtime, TextRenderer(), _input_fn(["/help", "/exit"]), project_trust=trust)

    lines = capsys.readouterr().out.splitlines()
    assert sum("jackAgent 交互式会话" in line for line in lines) == 1
    assert sum("审批 " in line for line in lines) == 1
    assert [line for line in lines if "项目配置" in line] == [expected]


def test_repl_banner_shows_configured_approval_policy(
    home_dir: Path, workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    runtime = SessionRuntime(
        config=Config.model_validate({"agent": {"approval": "auto"}}),
        session=session,
        model_name="m",
        model_factory=lambda _name: ScriptedChatModel(script=[]),
        ask=non_interactive_ask,
        memory=None,
    )

    run_repl(runtime, TextRenderer(), _input_fn(["/exit"]), project_trust=None)

    lines = capsys.readouterr().out.splitlines()
    assert [line for line in lines if "审批 " in line] == [
        f"  模型 m · 模式 auto · 审批 auto · 会话 {session.meta.id[:8]}"
    ]
    assert [line for line in lines if "项目配置" in line] == ["  项目配置 没有项目配置"]


def test_repl_unknown_command_reports_error_and_continues(
    home_dir: Path, workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    runtime = _runtime_for(session, ScriptedChatModel(script=[]))
    run_repl(runtime, TextRenderer(), _input_fn(["/bogus", "/exit"]), project_trust=None)

    captured = capsys.readouterr()
    assert "未知命令：/bogus" in captured.err
    assert "jackAgent 交互式会话" in captured.out


def test_repl_runs_turn_with_streaming_text_and_tool_cards(
    home_dir: Path, workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (workdir / "README.md").write_text("hello world\n", encoding="utf-8")
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="deepseek-chat")
    fake = ScriptedChatModel(
        script=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "read_file",
                        "args": {"file_path": "README.md"},
                        "id": "call_1",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content="总结：hello world"),
        ]
    )
    runtime = _runtime_for(session, fake)
    run_repl(
        runtime, TextRenderer(), _input_fn(["读一下 README 并总结", "/exit"]), project_trust=None
    )

    captured = capsys.readouterr()
    assert "工具调用 read_file" in captured.out
    assert "README.md" in captured.out
    assert "工具结果 read_file 成功" in captured.out
    assert "总结：hello world" in captured.out
    loaded = SessionStore().load(session.meta.id)
    assert [type(record).__name__ for record in loaded.records] == [
        "UserMessageRecord",
        "ToolCallRecord",
        "ToolResultRecord",
        "AssistantMessageRecord",
    ]


def test_repl_model_error_is_reported_and_repl_continues(
    home_dir: Path, workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="deepseek-chat")
    fake = ScriptedChatModel(script=[], fail_with="auth")
    runtime = _runtime_for(session, fake)
    run_repl(runtime, TextRenderer(), _input_fn(["你好", "/exit"]), project_trust=None)

    captured = capsys.readouterr()
    assert "模型鉴权失败" in captured.err
    assert "JACKAGENT_API_KEY" in captured.err
    loaded = SessionStore().load(session.meta.id)
    assert [type(record).__name__ for record in loaded.records] == ["UserMessageRecord"]


def test_repl_sessions_switches_session_and_warns_on_workspace_difference(
    home_dir: Path, tmp_path: Path, workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = SessionStore()
    other = tmp_path / "other"
    other.mkdir()
    session_a = store.create(cwd=workdir, workspace_extra_dirs=[], model="m-a")
    session_b = store.create(cwd=other, workspace_extra_dirs=[], model="m-b")
    session_current = store.create(cwd=workdir, workspace_extra_dirs=[], model="m-current")
    runtime = _runtime_for(session_current, ScriptedChatModel(script=[]))

    lines = [
        "/sessions",
        f"/sessions {session_a.meta.id}",
        f"/sessions {session_b.meta.id}",
        "/sessions missing-id",
        "/sessions",
        "/exit",
    ]
    run_repl(runtime, TextRenderer(), _input_fn(lines), project_trust=None)

    captured = capsys.readouterr()
    assert f"* {session_current.meta.id}" in captured.out
    assert f"  {session_a.meta.id}" in captured.out
    assert f"已切换到会话 {session_a.meta.id}" in captured.out
    assert f"注意：会话 {session_b.meta.id}" in captured.out
    assert "与当前不同" in captured.out
    assert "会话 ID 无效" in captured.err
    assert runtime.session.meta.id == session_b.meta.id
    assert f"* {session_b.meta.id}" in captured.out


def test_repl_switch_session_restores_history(
    home_dir: Path, workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = SessionStore()
    session_a = store.create(cwd=workdir, workspace_extra_dirs=[], model="m")
    session_a.append_user_message("旧问题")
    session_a.append_assistant_message("旧回答")
    current = store.create(cwd=workdir, workspace_extra_dirs=[], model="m")
    fake = ScriptedChatModel(script=[AIMessage(content="新回答")])
    runtime = _runtime_for(current, fake)

    run_repl(
        runtime,
        TextRenderer(),
        _input_fn([f"/sessions {session_a.meta.id}", "继续", "/exit"]),
        project_trust=None,
    )

    captured = capsys.readouterr()
    assert f"已切换到会话 {session_a.meta.id}" in captured.out
    assert "新回答" in captured.out
    seen_contents = [str(message.content) for message in fake.seen_messages[-1]]
    assert "旧问题" in seen_contents
    assert "旧回答" in seen_contents
    assert "继续" in seen_contents
    loaded = store.load(session_a.meta.id)
    assert [type(record).__name__ for record in loaded.records] == [
        "UserMessageRecord",
        "AssistantMessageRecord",
        "UserMessageRecord",
        "AssistantMessageRecord",
    ]


def test_repl_clear_starts_new_session_and_keeps_old_file(
    home_dir: Path, workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = SessionStore()
    session = store.create(cwd=workdir, workspace_extra_dirs=[], model="m")
    fake = ScriptedChatModel(
        script=[AIMessage(content="第一轮回答"), AIMessage(content="第二轮回答")]
    )
    runtime = _runtime_for(session, fake)

    run_repl(
        runtime,
        TextRenderer(),
        _input_fn(["第一轮问题", "/model other-model", "/clear", "第二轮问题", "/exit"]),
        project_trust=None,
    )

    captured = capsys.readouterr()
    assert runtime.session.meta.id != session.meta.id
    assert runtime.model_name == "deepseek-chat"
    assert (
        f"已开始新会话 {runtime.session.meta.id}，旧会话 {session.meta.id} 已保留。" in captured.out
    )
    old = store.load(session.meta.id)
    assert [type(record).__name__ for record in old.records] == [
        "UserMessageRecord",
        "AssistantMessageRecord",
    ]
    new = store.load(runtime.session.meta.id)
    assert new.meta.cwd == session.meta.cwd
    assert new.meta.workspace_extra_dirs == session.meta.workspace_extra_dirs
    assert new.meta.model == "deepseek-chat"
    assert [type(record).__name__ for record in new.records] == [
        "UserMessageRecord",
        "AssistantMessageRecord",
    ]
    first_record = new.records[0]
    assert isinstance(first_record, UserMessageRecord)
    assert first_record.content == "第二轮问题"
    seen_contents = [str(message.content) for message in fake.seen_messages[-1]]
    assert "第二轮问题" in seen_contents
    assert "第一轮问题" not in seen_contents


def test_repl_exits_on_eof(
    home_dir: Path, workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    runtime = _runtime_for(session, ScriptedChatModel(script=[]))
    run_repl(runtime, TextRenderer(), _input_fn([]), project_trust=None)
    captured = capsys.readouterr()
    assert "jackAgent 交互式会话" in captured.out


def test_repl_json_mode_writes_prompt_and_human_output_to_stderr(
    home_dir: Path,
    workdir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="deepseek-chat")
    runtime = _runtime_for(session, ScriptedChatModel(script=[]))
    monkeypatch.setattr(sys, "stdin", io.StringIO("/help\n/exit\n"))

    run_repl(runtime, JsonRenderer(), use_prompt_toolkit=False, project_trust=None)

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "可用命令" in captured.err
    assert "jackagent (deepseek-chat)> " in captured.err
