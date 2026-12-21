from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage

from jackagent.config import Config
from jackagent.core.events import Event
from jackagent.core.runner import SessionRuntime
from jackagent.core.session import SessionStore
from jackagent.security.policy import ApprovalChoice, ApprovalRequest
from jackagent.tools.ask_user import non_interactive_ask
from tests.unit.fakes import ScriptedChatModel

FS_TOOL_NAMES = ("ls", "read_file", "write_file", "edit_file", "delete", "glob", "grep")


def _call(name: str, args: dict[str, Any], call_id: str = "c1") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
    )


def _runtime(
    workdir: Path,
    script: Sequence[AIMessage],
    *,
    approval: str = "auto",
    extra_dirs: Sequence[Path] = (),
    tools_enabled: Sequence[str] | None = None,
    choices: Sequence[ApprovalChoice] = (),
) -> tuple[SessionRuntime, ScriptedChatModel, list[ApprovalRequest]]:
    config_data: dict[str, Any] = {
        "agent": {
            "approval": approval,
            "workspace_extra_dirs": [str(path) for path in extra_dirs],
        },
        "memory": {"auto_recall": False, "auto_retain": False},
    }
    if tools_enabled is not None:
        config_data["tools"] = {"enabled": list(tools_enabled)}
    config = Config.model_validate(config_data)
    session = SessionStore().create(
        cwd=workdir,
        workspace_extra_dirs=[str(path) for path in extra_dirs],
        model="m",
    )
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


def test_auto_policy_write_edit_delete_files_in_workspace(workdir: Path) -> None:
    target = workdir / "notes.txt"
    runtime, fake, asked = _runtime(
        workdir,
        [
            _call("write_file", {"file_path": "notes.txt", "content": "hello"}),
            AIMessage(content="已写入"),
        ],
    )

    events = list(runtime.run_turn("写文件"))
    assert asked == []
    assert target.read_text(encoding="utf-8") == "hello"
    ends = _tool_ends(events)
    assert len(ends) == 1
    assert ends[0].ok is True

    fake.script.extend(
        [
            _call(
                "edit_file",
                {"file_path": "notes.txt", "old_string": "hello", "new_string": "world"},
                "c2",
            ),
            AIMessage(content="已修改"),
        ]
    )
    events = list(runtime.run_turn("改文件"))
    assert target.read_text(encoding="utf-8") == "world"
    assert _tool_ends(events)[0].ok is True

    fake.script.extend(
        [
            _call("delete", {"file_path": "notes.txt"}, "c3"),
            AIMessage(content="已删除"),
        ]
    )
    events = list(runtime.run_turn("删文件"))
    assert not target.exists()
    assert _tool_ends(events)[0].ok is True


def test_auto_policy_ls_glob_grep_work_with_relative_paths(workdir: Path) -> None:
    (workdir / "alpha.txt").write_text("needle here\n", encoding="utf-8")
    sub = workdir / "sub"
    sub.mkdir()
    (sub / "beta.txt").write_text("another needle\n", encoding="utf-8")
    runtime, _fake, _ = _runtime(
        workdir,
        [
            _call("ls", {}),
            _call("glob", {"pattern": "*.txt"}, "c2"),
            _call("grep", {"pattern": "needle"}, "c3"),
            AIMessage(content="完成"),
        ],
    )

    events = list(runtime.run_turn("查看文件"))
    ends = _tool_ends(events)
    assert [end.ok for end in ends] == [True, True, True]
    assert "alpha.txt" in (ends[0].text or "")
    assert "beta.txt" in (ends[1].text or "")
    assert "alpha.txt" in (ends[2].text or "")
    assert "beta.txt" in (ends[2].text or "")


def test_ask_policy_write_file_requires_approval_and_allow_creates_file(workdir: Path) -> None:
    target = workdir / "notes.txt"
    runtime, _fake, asked = _runtime(
        workdir,
        [
            _call("write_file", {"file_path": "notes.txt", "content": "hello"}),
            AIMessage(content="已写入"),
        ],
        approval="ask",
        choices=[ApprovalChoice.ALLOW],
    )

    events = list(runtime.run_turn("写文件"))

    assert len(asked) == 1
    assert asked[0].tool == "write_file"
    assert asked[0].risk.value == "write"
    assert "notes.txt" in asked[0].summary
    assert "hello" in asked[0].summary
    assert [event.type for event in events].count("approval_required") == 1
    assert target.read_text(encoding="utf-8") == "hello"
    assert _tool_ends(events)[0].ok is True


def test_ask_policy_write_file_deny_leaves_file_absent(workdir: Path) -> None:
    target = workdir / "notes.txt"
    runtime, _fake, asked = _runtime(
        workdir,
        [
            _call("write_file", {"file_path": "notes.txt", "content": "hello"}),
            AIMessage(content="已放弃写入"),
        ],
        approval="ask",
        choices=[ApprovalChoice.DENY],
    )

    events = list(runtime.run_turn("写文件"))

    assert len(asked) == 1
    assert not target.exists()
    end = _tool_ends(events)[0]
    assert end.ok is False
    assert "用户拒绝了该工具调用" in (end.text or "")


def test_out_of_bounds_read_and_write_are_rejected_with_reason(
    tmp_path: Path, workdir: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.txt"
    secret.write_text("secret", encoding="utf-8")

    runtime, fake, _ = _runtime(
        workdir,
        [_call("read_file", {"file_path": str(secret)}), AIMessage(content="无法读取")],
    )
    events = list(runtime.run_turn("读外部文件"))
    end = _tool_ends(events)[0]
    assert end.ok is False
    payload = json.loads(end.text or "")
    assert payload["ok"] is False
    assert "路径越界" in payload["reason"]
    assert str(workdir.resolve()) in payload["reason"]

    target = outside / "evil.txt"
    fake.script.extend(
        [
            _call("write_file", {"file_path": str(target), "content": "evil"}, "c2"),
            AIMessage(content="无法写入"),
        ]
    )
    events = list(runtime.run_turn("写外部文件"))
    end = _tool_ends(events)[0]
    assert end.ok is False
    assert not target.exists()
    payload = json.loads(end.text or "")
    assert "路径越界" in payload["reason"]


def test_out_of_bounds_write_under_ask_skips_approval_and_is_rejected(
    tmp_path: Path, workdir: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    target = outside / "evil.txt"
    runtime, _fake, asked = _runtime(
        workdir,
        [
            _call("write_file", {"file_path": str(target), "content": "evil"}),
            AIMessage(content="无法写入"),
        ],
        approval="ask",
    )

    events = list(runtime.run_turn("写外部文件"))

    assert asked == []
    assert not target.exists()
    assert all(event.type != "approval_required" for event in events)
    end = _tool_ends(events)[0]
    assert end.ok is False
    assert "路径越界" in (end.text or "")


def test_symlink_escape_is_rejected(tmp_path: Path, workdir: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.txt"
    secret.write_text("secret", encoding="utf-8")
    link = workdir / "link.txt"
    link.symlink_to(secret)
    runtime, _fake, _ = _runtime(
        workdir,
        [_call("read_file", {"file_path": "link.txt"}), AIMessage(content="无法读取")],
    )

    events = list(runtime.run_turn("读链接"))

    end = _tool_ends(events)[0]
    assert end.ok is False
    text = end.text or ""
    assert "路径越界" in text
    assert "符号链接逃逸" in text


def test_extra_dir_file_is_accessible_and_outside_still_rejected(
    tmp_path: Path, workdir: Path
) -> None:
    extra = tmp_path / "extra"
    extra.mkdir()
    extra_file = extra / "data.txt"
    extra_file.write_text("extra content", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_file = outside / "secret.txt"
    outside_file.write_text("secret", encoding="utf-8")

    runtime, fake, _ = _runtime(
        workdir,
        [_call("read_file", {"file_path": str(extra_file)}), AIMessage(content="已读取")],
        extra_dirs=[extra],
    )

    events = list(runtime.run_turn("读额外目录"))
    end = _tool_ends(events)[0]
    assert end.ok is True
    assert "extra content" in (end.text or "")

    fake.script.extend(
        [
            _call("read_file", {"file_path": str(outside_file)}, "c2"),
            AIMessage(content="无法读取"),
        ]
    )
    events = list(runtime.run_turn("读外部目录"))
    end = _tool_ends(events)[0]
    assert end.ok is False
    assert "路径越界" in (end.text or "")

    fake.script.extend(
        [
            _call("grep", {"pattern": "extra", "path": str(extra)}, "c3"),
            AIMessage(content="已搜索"),
        ]
    )
    events = list(runtime.run_turn("搜索额外目录"))
    end = _tool_ends(events)[0]
    assert end.ok is True
    assert "data.txt" in (end.text or "")


def test_disabled_fs_group_hides_all_fs_tools(workdir: Path) -> None:
    runtime, fake, _ = _runtime(
        workdir,
        [AIMessage(content="回答")],
        tools_enabled=["ask_user"],
    )

    list(runtime.run_turn("你好"))

    bound = set(fake.bound_tool_names[-1])
    assert bound == {"ask_user"}
    assert bound.isdisjoint(FS_TOOL_NAMES)


def test_readonly_policy_hides_fs_write_tools(workdir: Path) -> None:
    runtime, fake, _ = _runtime(
        workdir,
        [AIMessage(content="只读回答")],
        approval="readonly",
    )

    list(runtime.run_turn("你好"))

    bound = set(fake.bound_tool_names[-1])
    assert {"ls", "read_file", "glob", "grep"} <= bound
    assert {"write_file", "edit_file", "delete", "run_shell"}.isdisjoint(bound)
