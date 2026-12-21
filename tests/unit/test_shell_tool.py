from __future__ import annotations

import json
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage

from jackagent.config import Config
from jackagent.core.events import Event
from jackagent.core.runner import SessionRuntime
from jackagent.core.session import SessionStore, session_tmp_dir
from jackagent.security.policy import ApprovalChoice, ApprovalRequest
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
        approve=approve,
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


def test_ask_remembered_shell_command_skips_second_approval(workdir: Path) -> None:
    runtime, _fake, asked = _runtime(
        workdir,
        [
            _call("echo first", call_id="c1"),
            AIMessage(content="第一轮"),
            _call("echo second", call_id="c2"),
            AIMessage(content="第二轮"),
        ],
        approval="ask",
        choices=[ApprovalChoice.REMEMBER],
    )

    list(runtime.run_turn("执行第一条命令"))
    assert len(asked) == 1

    events = list(runtime.run_turn("执行第二条命令"))

    assert len(asked) == 1
    assert all(event.type != "approval_required" for event in events)
    end = _tool_ends(events)[0]
    assert end.ok is True
    assert "second" in json.loads(end.text or "")["output"]
