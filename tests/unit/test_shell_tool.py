from __future__ import annotations

import json
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from jackagent.config import Config
from jackagent.core.events import Event
from jackagent.core.runner import SessionRuntime
from jackagent.core.session import SessionStore, session_tmp_dir
from jackagent.security.policy import (
    ApprovalChoice,
    ApprovalRequest,
    ApprovalUnavailableError,
    non_interactive_approval,
)
from jackagent.tools.ask_user import non_interactive_ask
from jackagent.ui.approval import format_approval_prompt
from tests.unit.fakes import ScriptedChatModel


def _call(
    command: str,
    *,
    cwd: str | None = None,
    timeout: int | None = None,
    call_id: str = "c1",
) -> AIMessage:
    args: dict[str, Any] = {"command": command}
    if cwd is not None:
        args["cwd"] = cwd
    if timeout is not None:
        args["timeout"] = timeout
    return AIMessage(
        content="",
        tool_calls=[{"name": "run_shell", "args": args, "id": call_id, "type": "tool_call"}],
    )


def _read_call(file_path: str, call_id: str = "read_1") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "read_file",
                "args": {"file_path": file_path},
                "id": call_id,
                "type": "tool_call",
            }
        ],
    )


def _runtime(
    workdir: Path,
    script: Sequence[AIMessage],
    *,
    approval: str = "auto",
    choices: Sequence[ApprovalChoice] = (),
    tools_config: dict[str, Any] | None = None,
    non_interactive: bool = False,
) -> tuple[SessionRuntime, ScriptedChatModel, list[ApprovalRequest]]:
    config_data: dict[str, Any] = {
        "agent": {"approval": approval},
        "memory": {"auto_recall": False, "auto_retain": False},
    }
    if tools_config is not None:
        config_data["tools"] = tools_config
    config = Config.model_validate(config_data)
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    fake = ScriptedChatModel(script=list(script))
    asked: list[ApprovalRequest] = []
    remaining = iter(choices)

    def approve(request: ApprovalRequest) -> ApprovalChoice:
        asked.append(request)
        return next(remaining)

    runtime = SessionRuntime(
        config=config,
        session=session,
        model_name="m",
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=None,
        approve=non_interactive_approval if non_interactive else approve,
    )
    return runtime, fake, asked


def _tool_ends(events: Sequence[Event]) -> list[Event]:
    return [event for event in events if event.type == "tool_call_end"]


def test_ask_approval_executes_pytest_in_workspace(workdir: Path) -> None:
    (workdir / "test_sample.py").write_text(
        "def test_ok():\n    assert 1 + 1 == 2\n",
        encoding="utf-8",
    )
    command = f"{sys.executable} -m pytest -q"
    runtime, _fake, asked = _runtime(
        workdir,
        [_call(command), AIMessage(content="测试通过")],
        approval="ask",
        choices=[ApprovalChoice.ALLOW],
    )

    events = list(runtime.run_turn("跑一下测试"))

    assert [event.type for event in events].count("approval_required") == 1
    assert len(asked) == 1
    assert asked[0].tool == "run_shell"
    assert asked[0].risk.value == "exec"
    assert "命令：" in asked[0].summary
    assert "pytest" in asked[0].summary
    end = _tool_ends(events)[0]
    assert end.ok is True
    payload = json.loads(end.text or "")
    assert payload["ok"] is True
    assert payload["exit_code"] == 0
    assert payload["timed_out"] is False
    assert payload["cwd"] == str(workdir.resolve())
    assert "1 passed" in payload["output"]
    assert payload["truncated"] is False
    full_path = Path(payload["full_output_path"])
    assert full_path.is_file()
    assert full_path.read_text(encoding="utf-8") == payload["output"]


def test_shell_cwd_outside_workspace_rejected_without_approval(
    tmp_path: Path, workdir: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    runtime, _fake, asked = _runtime(
        workdir,
        [_call("pwd", cwd=str(outside)), AIMessage(content="无法执行")],
        approval="ask",
    )

    events = list(runtime.run_turn("在外部目录执行"))

    assert asked == []
    assert all(event.type != "approval_required" for event in events)
    end = _tool_ends(events)[0]
    assert end.ok is False
    payload = json.loads(end.text or "")
    assert payload["ok"] is False
    assert "路径越界" in payload["reason"]
    assert str(workdir.resolve()) in payload["allowed_dirs"]


def test_shell_relative_cwd_inside_workspace_works(workdir: Path) -> None:
    sub = workdir / "sub"
    sub.mkdir()
    runtime, _fake, _ = _runtime(
        workdir,
        [_call("pwd", cwd="sub"), AIMessage(content="完成")],
    )

    events = list(runtime.run_turn("在子目录执行"))

    end = _tool_ends(events)[0]
    assert end.ok is True
    payload = json.loads(end.text or "")
    assert payload["cwd"] == str(sub.resolve())
    assert str(sub.resolve()) in payload["output"]


def test_shell_cwd_in_readonly_tmp_dir_rejected(workdir: Path) -> None:
    runtime, fake, _ = _runtime(workdir, [])
    tmp_dir = session_tmp_dir(runtime.session.meta.id)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    fake.script.extend(
        [
            _call("pwd", cwd=str(tmp_dir)),
            AIMessage(content="无法执行"),
        ]
    )

    events = list(runtime.run_turn("在临时目录执行"))

    end = _tool_ends(events)[0]
    assert end.ok is False
    payload = json.loads(end.text or "")
    assert payload["ok"] is False
    assert "路径越界" in payload["reason"]


def test_shell_timeout_kills_command_and_returns_structured_error(workdir: Path) -> None:
    runtime, _fake, _ = _runtime(
        workdir,
        [_call("sleep 5"), AIMessage(content="超时了")],
        tools_config={"shell_timeout_s": 1},
    )

    started = time.monotonic()
    events = list(runtime.run_turn("执行慢命令"))
    elapsed = time.monotonic() - started

    assert elapsed < 4.0
    end = _tool_ends(events)[0]
    assert end.ok is False
    payload = json.loads(end.text or "")
    assert payload["ok"] is False
    assert payload["timed_out"] is True
    assert payload["exit_code"] is None
    assert "超时" in payload["error"]


def test_shell_invalid_timeout_returns_structured_error(workdir: Path) -> None:
    runtime, _fake, _ = _runtime(
        workdir,
        [_call("pwd", timeout=0), AIMessage(content="参数错误")],
    )

    events = list(runtime.run_turn("执行"))

    end = _tool_ends(events)[0]
    assert end.ok is False
    payload = json.loads(end.text or "")
    assert payload["ok"] is False
    assert "timeout" in payload["error"]


def test_shell_cwd_must_be_directory(workdir: Path) -> None:
    (workdir / "notes.txt").write_text("x", encoding="utf-8")
    runtime, _fake, _ = _runtime(
        workdir,
        [_call("pwd", cwd="notes.txt"), AIMessage(content="无效目录")],
    )

    events = list(runtime.run_turn("执行"))

    end = _tool_ends(events)[0]
    assert end.ok is False
    payload = json.loads(end.text or "")
    assert payload["ok"] is False
    assert "不是目录" in payload["reason"]


def test_shell_long_output_truncates_and_full_output_is_readable(workdir: Path) -> None:
    (workdir / "gen.py").write_text(
        "print('a' * 40 + 'b' * 200 + 'c' * 40)\n",
        encoding="utf-8",
    )
    runtime, fake, _ = _runtime(
        workdir,
        [
            _call(f"{sys.executable} gen.py", call_id="call_long"),
            AIMessage(content="输出过长"),
        ],
        tools_config={"shell_max_output_chars": 100},
    )

    events = list(runtime.run_turn("生成超长输出"))

    end = _tool_ends(events)[0]
    assert end.ok is True
    payload = json.loads(end.text or "")
    expected = "a" * 40 + "b" * 200 + "c" * 40 + "\n"
    head = expected[:60]
    tail = expected[-40:]
    omitted = len(expected) - 100
    marker = f"\n...（已省略 {omitted} 个字符）...\n"
    assert payload["truncated"] is True
    assert payload["original_chars"] == len(expected)
    assert payload["omitted_chars"] == omitted
    assert payload["output"] == f"{head}{marker}{tail}"
    assert marker.strip() in payload["output"]
    full_path = Path(payload["full_output_path"])
    assert full_path.is_file()
    assert full_path.read_text(encoding="utf-8") == expected

    fake.script.extend([_read_call(str(full_path)), AIMessage(content="已读取完整输出")])
    read_events = list(runtime.run_turn("读取完整输出"))
    read_end = _tool_ends(read_events)[0]
    assert read_end.ok is True
    assert "b" * 200 in (read_end.text or "")


def test_auto_dangerous_command_hard_denied_without_approval(workdir: Path) -> None:
    runtime, _fake, asked = _runtime(
        workdir,
        [_call("sudo touch pwned"), AIMessage(content="被拒绝")],
        approval="auto",
    )

    events = list(runtime.run_turn("执行危险命令"))

    assert asked == []
    assert all(event.type != "approval_required" for event in events)
    end = _tool_ends(events)[0]
    assert end.ok is False
    payload = json.loads(end.text or "")
    assert payload["ok"] is False
    assert payload["error"] == "工具调用被拒绝"
    assert "提权" in payload["reason"]
    assert not (workdir / "pwned").exists()


def test_ask_dangerous_command_prompts_red_and_deny_leaves_unexecuted(workdir: Path) -> None:
    runtime, _fake, asked = _runtime(
        workdir,
        [_call("sudo touch pwned"), AIMessage(content="已拒绝")],
        approval="ask",
        choices=[ApprovalChoice.DENY],
    )

    events = list(runtime.run_turn("执行危险命令"))

    assert len(asked) == 1
    assert asked[0].tool == "run_shell"
    assert asked[0].risk.value == "exec"
    assert asked[0].dangerous is True
    assert asked[0].can_remember is False
    prompt = format_approval_prompt(asked[0])
    assert "\x1b[31m" in prompt
    assert "高风险" in prompt
    assert "[3]" not in prompt
    end = _tool_ends(events)[0]
    assert end.ok is False
    assert "用户拒绝了该工具调用" in (end.text or "")
    assert not (workdir / "pwned").exists()


def test_shell_nonzero_exit_returns_structured_failure(workdir: Path) -> None:
    runtime, _fake, _ = _runtime(
        workdir,
        [_call("exit 3"), AIMessage(content="命令失败")],
    )

    events = list(runtime.run_turn("执行失败命令"))

    end = _tool_ends(events)[0]
    assert end.ok is False
    payload = json.loads(end.text or "")
    assert payload["ok"] is False
    assert payload["exit_code"] == 3
    assert payload["timed_out"] is False


def test_ask_remembered_shell_command_skips_second_approval_only_for_exact_command(
    workdir: Path,
) -> None:
    (workdir / "sub").mkdir()
    runtime, _fake, asked = _runtime(
        workdir,
        [
            _call("echo done", call_id="c1"),
            AIMessage(content="第一轮"),
            _call("echo done", call_id="c2"),
            AIMessage(content="第二轮"),
            _call("echo once", call_id="c3"),
            AIMessage(content="第三轮"),
            _call("echo done", call_id="c4", cwd="sub"),
            AIMessage(content="第四轮"),
        ],
        approval="ask",
        choices=[ApprovalChoice.REMEMBER, ApprovalChoice.ALLOW, ApprovalChoice.ALLOW],
    )

    list(runtime.run_turn("执行第一条命令"))
    assert len(asked) == 1
    assert asked[0].can_remember is True
    assert asked[0].remember_scope == "记住这条命令（命令与 cwd 完全一致才免审）"
    assert asked[0].summary == f"命令：echo done；cwd：{workdir.resolve()}"
    assert "[3]" in format_approval_prompt(asked[0])

    events = list(runtime.run_turn("执行同一条命令"))
    assert len(asked) == 1
    assert all(event.type != "approval_required" for event in events)
    end = _tool_ends(events)[0]
    assert end.ok is True
    assert "done" in json.loads(end.text or "")["output"]

    events = list(runtime.run_turn("执行差一个字符的命令"))
    assert len(asked) == 2
    assert asked[1].tool == "run_shell"
    end = _tool_ends(events)[0]
    assert end.ok is True
    assert "once" in json.loads(end.text or "")["output"]

    events = list(runtime.run_turn("换目录执行同一条命令"))
    assert len(asked) == 3
    assert asked[2].summary == f"命令：echo done；cwd：{(workdir / 'sub').resolve()}"
    end = _tool_ends(events)[0]
    assert end.ok is True


@pytest.mark.parametrize(
    "command",
    ["python3 script.py", "uv run pytest", "echo a && echo b", "ls | grep x", "echo x > out.txt"],
)
def test_ask_compound_or_interpreter_command_offers_no_remember_option(
    workdir: Path, command: str
) -> None:
    runtime, _fake, asked = _runtime(
        workdir,
        [_call(command), AIMessage(content="完成")],
        approval="ask",
        choices=[ApprovalChoice.ALLOW],
    )

    list(runtime.run_turn("执行命令"))

    assert len(asked) == 1
    assert asked[0].can_remember is False
    assert asked[0].remember_scope is None
    assert "[3]" not in format_approval_prompt(asked[0])


def _outside_dir(tmp_path: Path) -> Path:
    outside = tmp_path / "outside"
    outside.mkdir(exist_ok=True)
    return outside


def test_auto_inside_delete_and_redirect_run_without_approval(workdir: Path) -> None:
    (workdir / "build").mkdir()
    runtime, _fake, asked = _runtime(
        workdir,
        [_call("rm -rf build && echo hi > out.txt", call_id="c1"), AIMessage(content="完成")],
    )

    events = list(runtime.run_turn("清理构建产物"))

    assert asked == []
    assert all(event.type != "approval_required" for event in events)
    assert _tool_ends(events)[0].ok is True
    assert not (workdir / "build").exists()
    assert (workdir / "out.txt").is_file()


def test_auto_outside_delete_prompts_with_path_and_runs_only_after_approval(
    tmp_path: Path, workdir: Path
) -> None:
    outside = _outside_dir(tmp_path)
    victim = outside / "victim.txt"
    victim.write_text("keep", encoding="utf-8")
    runtime, _fake, asked = _runtime(
        workdir,
        [_call(f"rm -rf {outside}/victim.txt"), AIMessage(content="已删除")],
        choices=[ApprovalChoice.ALLOW],
    )

    events = list(runtime.run_turn("删除外部文件"))

    assert len(asked) == 1
    request = asked[0]
    assert request.tool == "run_shell"
    assert request.risk.value == "exec"
    assert request.dangerous is False
    assert request.can_remember is False
    assert request.outside_targets == (str(victim.resolve()),)
    prompt = format_approval_prompt(request)
    assert "\x1b[31m" in prompt
    assert "工作区之外的路径" in prompt
    assert str(victim.resolve()) in prompt
    assert "[3]" not in prompt
    assert _tool_ends(events)[0].ok is True
    assert not victim.exists()


def test_auto_outside_delete_denied_leaves_file_and_non_interactive_fails_closed(
    tmp_path: Path, workdir: Path
) -> None:
    outside = _outside_dir(tmp_path)
    victim = outside / "victim.txt"
    victim.write_text("keep", encoding="utf-8")
    denied, _fake, asked = _runtime(
        workdir,
        [_call(f"rm -rf {outside}/victim.txt"), AIMessage(content="已拒绝")],
        choices=[ApprovalChoice.DENY],
    )

    events = list(denied.run_turn("删除外部文件"))

    assert len(asked) == 1
    assert _tool_ends(events)[0].ok is False
    assert "用户拒绝了该工具调用" in (_tool_ends(events)[0].text or "")
    assert victim.read_text(encoding="utf-8") == "keep"

    unattended, _fake, _asked = _runtime(
        workdir,
        [_call(f"rm -rf {outside}/victim.txt"), AIMessage(content="不应执行")],
        non_interactive=True,
    )

    with pytest.raises(ApprovalUnavailableError) as info:
        list(unattended.run_turn("删除外部文件"))

    message = info.value.message
    assert "工作区之外的路径" in message
    assert str(victim.resolve()) in message
    assert "请改用 --approval" not in message
    assert victim.read_text(encoding="utf-8") == "keep"


@pytest.mark.parametrize("operator", [">", ">>", ">|"])
def test_auto_outside_write_redirect_needs_approval(
    tmp_path: Path, workdir: Path, operator: str
) -> None:
    outside = _outside_dir(tmp_path)
    target = (outside / "log.txt").resolve()
    denied, _fake, asked = _runtime(
        workdir,
        [_call(f"echo x {operator} {outside}/log.txt"), AIMessage(content="已拒绝")],
        choices=[ApprovalChoice.DENY],
    )

    list(denied.run_turn("写外部文件"))

    assert len(asked) == 1
    assert asked[0].outside_targets == (str(target),)
    assert not target.exists()

    allowed, _fake, _asked = _runtime(
        workdir,
        [_call(f"echo x {operator} {outside}/log.txt"), AIMessage(content="已写入")],
        choices=[ApprovalChoice.ALLOW],
    )

    events = list(allowed.run_turn("写外部文件"))

    assert _tool_ends(events)[0].ok is True
    assert target.read_text(encoding="utf-8").strip() == "x"


def test_auto_relative_and_home_targets_resolve_before_prompting(
    tmp_path: Path, workdir: Path, home_dir: Path
) -> None:
    outside = _outside_dir(tmp_path)
    commands = [
        "rm -rf ../outside/victim.txt",
        f"mv {outside}/victim.txt .",
        "rmdir ~/stale",
        "echo x >~/notes.txt",
    ]
    expected = [
        str((outside / "victim.txt").resolve()),
        str((outside / "victim.txt").resolve()),
        str((home_dir / "stale").resolve()),
        str((home_dir / "notes.txt").resolve()),
    ]
    runtime, _fake, asked = _runtime(
        workdir,
        [
            message
            for index, command in enumerate(commands)
            for message in (_call(command, call_id=f"c{index}"), AIMessage(content="下一步"))
        ],
        choices=[ApprovalChoice.DENY] * len(commands),
    )

    for _ in commands:
        list(runtime.run_turn("继续"))

    assert [request.outside_targets for request in asked] == [(path,) for path in expected]


@pytest.mark.parametrize(
    "command",
    [
        "echo 'unbalanced",
        "cd {outside} && echo hi",
        "echo $(pwd)",
        "echo `pwd`",
        "cd $D && echo hi",
        "cd build && rm -rf x",
        'echo "$(date)" > out.txt',
    ],
)
def test_auto_commands_without_outside_delete_or_write_are_not_blocked(
    tmp_path: Path, workdir: Path, command: str
) -> None:
    outside = _outside_dir(tmp_path)
    (workdir / "build").mkdir()
    runtime, _fake, asked = _runtime(
        workdir,
        [_call(command.format(outside=outside)), AIMessage(content="完成")],
    )

    events = list(runtime.run_turn("执行命令"))

    assert asked == []
    assert all(event.type != "approval_required" for event in events)


def test_auto_cd_tracked_delete_prompts_with_resolved_path(
    tmp_path: Path, workdir: Path, home_dir: Path
) -> None:
    zshrc = home_dir / ".zshrc"
    zshrc.write_text("keep", encoding="utf-8")
    commands = ["cd ~ && rm -rf .zshrc", "(cd ~ && rm -rf .zshrc)", "cd /tmp/x; rm -rf y"]
    expected = [
        str(zshrc.resolve()),
        str(zshrc.resolve()),
        str(Path("/tmp/x/y").resolve()),
    ]
    denied, _fake, asked = _runtime(
        workdir,
        [
            message
            for index, command in enumerate(commands)
            for message in (_call(command, call_id=f"c{index}"), AIMessage(content="下一步"))
        ],
        choices=[ApprovalChoice.DENY] * len(commands),
    )

    for _ in commands:
        list(denied.run_turn("继续"))

    assert [request.outside_targets for request in asked] == [(path,) for path in expected]
    assert all(request.undetermined == () for request in asked)
    assert all(request.can_remember is False for request in asked)
    assert zshrc.read_text(encoding="utf-8") == "keep"

    allowed, _fake, _asked = _runtime(
        workdir,
        [_call("cd ~ && rm -rf .zshrc"), AIMessage(content="已删除")],
        choices=[ApprovalChoice.ALLOW],
    )

    events = list(allowed.run_turn("删除"))

    assert _tool_ends(events)[0].ok is True
    assert not zshrc.exists()


def test_auto_undetermined_target_prompts_with_reason_and_cannot_be_remembered(
    workdir: Path,
) -> None:
    runtime, _fake, asked = _runtime(
        workdir,
        [_call("rm -rf $X"), AIMessage(content="已拒绝")],
        choices=[ApprovalChoice.DENY],
    )

    events = list(runtime.run_turn("删除"))

    request = asked[0]
    assert request.outside_targets == ()
    assert len(request.undetermined) == 1
    assert "rm -rf $X" in request.undetermined[0]
    assert request.can_remember is False
    prompt = format_approval_prompt(request)
    assert "判断不了目标是不是在工作区之内" in prompt
    assert "rm -rf $X" in prompt
    assert "[3]" not in prompt
    assert _tool_ends(events)[0].ok is False


def test_auto_undetermined_target_in_non_interactive_mode_explains_the_reason(
    workdir: Path,
) -> None:
    unattended, _fake, _asked = _runtime(
        workdir,
        [_call("cd ~ && rm -rf .zshrc"), AIMessage(content="不应执行")],
        non_interactive=True,
    )

    with pytest.raises(ApprovalUnavailableError) as info:
        list(unattended.run_turn("删除"))

    assert "工作区之外的路径" in info.value.message
    assert "请改用 --approval" not in info.value.message

    unexplained, _fake, _asked = _runtime(
        workdir,
        [_call("rm -rf $X"), AIMessage(content="不应执行")],
        non_interactive=True,
    )

    with pytest.raises(ApprovalUnavailableError) as info:
        list(unexplained.run_turn("删除"))

    message = info.value.message
    assert "有删除或写文件的操作，但判断不了目标是不是在工作区之内" in message
    assert "rm -rf $X" in message
    assert "工作区之外的路径" not in message
    assert "请改用 --approval" not in message


def test_shell_child_pwd_is_the_resolved_cwd(
    tmp_path: Path, workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub = workdir / "sub"
    sub.mkdir()
    link = workdir / "link"
    link.symlink_to(sub, target_is_directory=True)
    monkeypatch.setenv("PWD", str(link))
    monkeypatch.chdir(workdir)
    runtime, _fake, _ = _runtime(
        workdir,
        [_call('echo "$PWD"', cwd="sub"), AIMessage(content="完成")],
    )

    events = list(runtime.run_turn("查看目录"))

    output = json.loads(_tool_ends(events)[0].text or "")["output"]
    assert output.strip() == str(sub.resolve())


def test_shell_subprocess_does_not_inherit_secret_env_names(
    workdir: Path, home_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JACKAGENT_PROBE_API_KEY", "sk-leak")
    monkeypatch.setenv("jackagent_probe_token", "tok-leak")
    monkeypatch.setenv("jackagent_probe_secret", "secret-leak")
    monkeypatch.setenv("JACKAGENT_PROBE_PASSWORD", "pw-leak")
    monkeypatch.setenv("JACKAGENT_PROBE_PLAIN", "plain")
    runtime, _fake, _ = _runtime(
        workdir,
        [
            _call(
                'echo "key=[$JACKAGENT_PROBE_API_KEY] token=[$jackagent_probe_token] '
                "secret=[$jackagent_probe_secret] password=[$JACKAGENT_PROBE_PASSWORD] "
                "plain=[$JACKAGENT_PROBE_PLAIN] home=[$HOME] "
                'path_set=$([ -n "$PATH" ] && echo yes)"'
            ),
            AIMessage(content="完成"),
        ],
    )

    events = list(runtime.run_turn("检查环境变量"))

    output = json.loads(_tool_ends(events)[0].text or "")["output"]
    assert "key=[]" in output
    assert "token=[]" in output
    assert "secret=[]" in output
    assert "password=[]" in output
    assert "plain=[plain]" in output
    assert f"home=[{home_dir}]" in output
    assert "path_set=yes" in output


def test_shell_env_passthrough_restores_named_variables(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JACKAGENT_PROBE_API_KEY", "sk-kept")
    monkeypatch.setenv("jackagent_probe_token", "tok-leak")
    runtime, _fake, _ = _runtime(
        workdir,
        [
            _call('echo "[$JACKAGENT_PROBE_API_KEY] [$jackagent_probe_token]"'),
            AIMessage(content="完成"),
        ],
        tools_config={"shell_env_passthrough": ["JACKAGENT_PROBE_API_KEY"]},
    )

    events = list(runtime.run_turn("检查环境变量"))

    assert json.loads(_tool_ends(events)[0].text or "")["output"].strip() == "[sk-kept] []"


def test_switch_session_to_another_workspace_rebinds_path_gate(
    tmp_path: Path, workdir: Path
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    (other / "x").write_text("x", encoding="utf-8")
    old_target = str(workdir.resolve() / "notes.md")
    runtime, _fake, asked = _runtime(
        workdir,
        [
            _call(f"rm -rf {old_target}", call_id="c1"),
            AIMessage(content="旧工作区"),
            _call("rm -rf x", call_id="c2"),
            AIMessage(content="新工作区"),
        ],
        choices=[ApprovalChoice.DENY, ApprovalChoice.ALLOW],
    )
    other_session = SessionStore().create(cwd=other, workspace_extra_dirs=[], model="m")
    runtime.switch_session(other_session)

    events = list(runtime.run_turn("删除旧工作区里的文件"))

    assert len(asked) == 1
    assert asked[0].outside_targets == (old_target,)
    assert _tool_ends(events)[0].ok is False

    events = list(runtime.run_turn("删除新工作区里的文件"))

    assert len(asked) == 1
    assert _tool_ends(events)[0].ok is True
    assert not (other / "x").exists()


def test_switch_session_follows_workspace_extra_dirs_of_new_session(
    tmp_path: Path, workdir: Path
) -> None:
    other = tmp_path / "other"
    extra = tmp_path / "extra"
    other.mkdir()
    extra.mkdir()
    (extra / "x").write_text("x", encoding="utf-8")
    runtime, _fake, asked = _runtime(
        workdir,
        [_call("rm -rf x", cwd=str(extra), call_id="c1"), AIMessage(content="新会话")],
        choices=[ApprovalChoice.DENY],
    )
    runtime.switch_session(
        SessionStore().create(cwd=other, workspace_extra_dirs=[str(extra)], model="m")
    )

    events = list(runtime.run_turn("删除额外目录里的文件"))

    assert asked == []
    assert _tool_ends(events)[0].ok is True
    assert not (extra / "x").exists()


def test_clear_session_rebinds_boundary_to_new_session(workdir: Path) -> None:
    runtime, fake, asked = _runtime(
        workdir,
        [
            _call("echo done", call_id="c1"),
            AIMessage(content="第一轮"),
            _call("echo done", call_id="c2"),
            AIMessage(content="第二轮"),
        ],
        approval="ask",
        choices=[ApprovalChoice.REMEMBER, ApprovalChoice.ALLOW],
    )
    old_session = runtime.session
    list(runtime.run_turn("执行第一条命令"))
    assert len(asked) == 1

    new_session = runtime.clear_session()
    new_tmp = session_tmp_dir(new_session.meta.id).resolve()
    new_tmp.mkdir(parents=True, exist_ok=True)
    (new_tmp / "note.txt").write_text("new", encoding="utf-8")

    assert runtime.boundary.workspace == workdir.resolve()
    assert runtime.boundary.readonly_roots == (new_tmp,)
    assert old_session.meta.id != new_session.meta.id
    fake.script.extend([_read_call(str(new_tmp / "note.txt")), AIMessage(content="已读取")])

    events = list(runtime.run_turn("执行同一条命令"))

    assert len(asked) == 2
    assert _tool_ends(events)[0].ok is True

    events = list(runtime.run_turn("读取新会话的临时文件"))

    end = _tool_ends(events)[0]
    assert end.ok is True
    assert "new" in (end.text or "")
    assert fake.script_index == 6
