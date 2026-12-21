from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from langchain_core.messages import AIMessage

from jackagent.config import Config
from jackagent.core.runner import SessionRuntime
from jackagent.core.session import (
    ApprovalRecord,
    AssistantMessageRecord,
    SessionStore,
)
from jackagent.core.skills import SkillName, load_skill_prompt
from jackagent.security.policy import ApprovalChoice, ApprovalRequest
from jackagent.tools.ask_user import non_interactive_ask
from tests.unit.fakes import ScriptedChatModel

SAMPLE_REPO = Path(__file__).resolve().parents[1] / "fixtures" / "sample_repo"


def _call(name: str, args: dict[str, object], call_id: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
    )


def test_coding_loop_locates_fixes_tests_and_explains(workdir: Path) -> None:
    shutil.copytree(SAMPLE_REPO, workdir, dirs_exist_ok=True)
    command = f"{sys.executable} -m pytest -q"
    explanation = (
        "已修复 calculator.py 的 add 函数：原实现返回 a - b，已改为 a + b；运行 pytest 全部通过。"
    )
    fake = ScriptedChatModel(
        script=[
            _call("grep", {"pattern": "def add"}, "g1"),
            _call("read_file", {"file_path": "calculator.py"}, "r1"),
            _call(
                "edit_file",
                {
                    "file_path": "calculator.py",
                    "old_string": "return a - b",
                    "new_string": "return a + b",
                },
                "e1",
            ),
            _call("run_shell", {"command": command}, "s1"),
            AIMessage(content=explanation),
        ]
    )
    config = Config.model_validate(
        {
            "agent": {"approval": "ask", "mode": "auto"},
            "memory": {"auto_recall": False, "auto_retain": False},
        }
    )
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    asked: list[ApprovalRequest] = []
    choices = iter([ApprovalChoice.ALLOW, ApprovalChoice.ALLOW])

    def approve(request: ApprovalRequest) -> ApprovalChoice:
        asked.append(request)
        return next(choices)

    runtime = SessionRuntime(
        config=config,
        session=session,
        model_name="m",
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=None,
        approve=approve,
    )

    events = list(runtime.run_turn("测试报错了，帮我修一下 calculator.py 里的 bug"))

    assert (workdir / "calculator.py").read_text(encoding="utf-8") == (
        "def add(a: int, b: int) -> int:\n    return a + b\n"
    )
    assert runtime.active_skill == SkillName.CODING
    assert load_skill_prompt(SkillName.CODING) in str(fake.seen_messages[0][0].content)

    ends = [event for event in events if event.type == "tool_call_end"]
    assert [event.tool for event in ends] == ["grep", "read_file", "edit_file", "run_shell"]
    assert all(event.ok for event in ends)
    payload = json.loads(ends[-1].text or "")
    assert payload["ok"] is True
    assert payload["exit_code"] == 0
    assert "passed" in payload["output"]

    approval_events = [event for event in events if event.type == "approval_required"]
    assert [event.tool for event in approval_events] == ["edit_file", "run_shell"]
    assert [event.risk for event in approval_events] == ["write", "exec"]
    assert [request.tool for request in asked] == ["edit_file", "run_shell"]

    approvals = [record for record in session.records if isinstance(record, ApprovalRecord)]
    assert [(record.call_id, record.decision) for record in approvals] == [
        ("e1", "allow"),
        ("s1", "allow"),
    ]

    deltas = "".join(event.text or "" for event in events if event.type == "text_delta")
    assert deltas == explanation
    assistant = session.records[-1]
    assert isinstance(assistant, AssistantMessageRecord)
    assert assistant.content == explanation

    expected_tools = sorted(fake.bound_tool_names[0])
    assert all(sorted(names) == expected_tools for names in fake.bound_tool_names)
    assert {"grep", "read_file", "edit_file", "run_shell"} <= set(expected_tools)
