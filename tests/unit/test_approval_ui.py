from __future__ import annotations

import pytest

from jackagent.security.policy import ApprovalChoice, ApprovalRequest, ApprovalUnavailableError
from jackagent.tools.registry import RiskLevel
from jackagent.ui.approval import (
    format_approval_prompt,
    interactive_approval,
    make_approval_callback,
    parse_approval_choice,
)


def _request(
    *,
    tool: str = "hindsight_retain",
    risk: RiskLevel = RiskLevel.WRITE,
    args: dict[str, object] | None = None,
    summary: str = "待写入内容：用户偏好 uv",
    dangerous: bool = False,
    can_remember: bool = True,
    remember_scope: str | None = None,
    outside_targets: tuple[str, ...] = (),
    undetermined: tuple[str, ...] = (),
) -> ApprovalRequest:
    return ApprovalRequest(
        call_id="c1",
        tool=tool,
        risk=risk,
        args={} if args is None else args,
        summary=summary,
        dangerous=dangerous,
        can_remember=can_remember,
        remember_scope=remember_scope,
        outside_targets=outside_targets,
        undetermined=undetermined,
    )


def test_parse_approval_choice_accepts_numbers_words_and_rejects_remember_when_forbidden() -> None:
    assert parse_approval_choice("1", True) == ApprovalChoice.ALLOW
    assert parse_approval_choice("允许", True) == ApprovalChoice.ALLOW
    assert parse_approval_choice("y", True) == ApprovalChoice.ALLOW
    assert parse_approval_choice("2", True) == ApprovalChoice.DENY
    assert parse_approval_choice("拒绝", True) == ApprovalChoice.DENY
    assert parse_approval_choice("n", True) == ApprovalChoice.DENY
    assert parse_approval_choice("3", True) == ApprovalChoice.REMEMBER
    assert parse_approval_choice("记住", True) == ApprovalChoice.REMEMBER
    assert parse_approval_choice("remember", True) == ApprovalChoice.REMEMBER
    assert parse_approval_choice("3", False) is None
    assert parse_approval_choice("记住", False) is None
    assert parse_approval_choice("bogus", True) is None


def test_format_approval_prompt_shows_retain_content_and_options() -> None:
    prompt = format_approval_prompt(_request(summary="待写入内容：用户偏好 uv；标签：source:model"))
    assert "hindsight_retain" in prompt
    assert "write" in prompt
    assert "待写入内容：用户偏好 uv" in prompt
    assert "[1] 允许" in prompt
    assert "[2] 拒绝" in prompt
    assert "[3] 允许并记住（本会话有效）" in prompt
    assert "记住：" not in prompt


def test_format_approval_prompt_states_remember_scope() -> None:
    prompt = format_approval_prompt(
        _request(
            tool="write_file",
            summary="路径：a.txt；内容：你好",
            remember_scope="仅此文件 /workspace/a.txt",
        )
    )
    assert "[3] 允许并记住（本会话有效）\n记住：仅此文件 /workspace/a.txt" in prompt
    without_remember = format_approval_prompt(
        _request(remember_scope="仅此文件 /workspace/a.txt", can_remember=False)
    )
    assert "记住：" not in without_remember


def test_format_approval_prompt_marks_dangerous_and_not_rememberable() -> None:
    prompt = format_approval_prompt(
        _request(
            tool="run_shell",
            risk=RiskLevel.EXEC,
            summary="命令：sudo rm -rf /",
            dangerous=True,
            can_remember=False,
        )
    )
    assert "高风险" in prompt
    assert "不可记住" in prompt
    assert "\x1b[31m警告：该调用命中高风险命令规则，本次不可记住。\x1b[0m" in prompt
    assert "[3]" not in prompt
    assert "命令：sudo rm -rf /" in prompt


def test_format_approval_prompt_lists_outside_targets_in_red_without_remember() -> None:
    prompt = format_approval_prompt(
        _request(
            tool="run_shell",
            risk=RiskLevel.EXEC,
            summary="命令：rm -rf /elsewhere/x /elsewhere/y",
            can_remember=False,
            outside_targets=("/elsewhere/x", "/elsewhere/y"),
        )
    )
    assert (
        "\x1b[31m警告：该命令要删除或覆盖工作区之外的路径，需要你确认：/elsewhere/x、/elsewhere/y\x1b[0m"
        in prompt
    )
    assert "高风险" not in prompt
    assert "记住：" not in prompt
    assert "[3]" not in prompt
    assert "命令：rm -rf /elsewhere/x /elsewhere/y" in prompt


def test_format_approval_prompt_explains_undetermined_targets_in_red() -> None:
    prompt = format_approval_prompt(
        _request(
            tool="run_shell",
            risk=RiskLevel.EXEC,
            summary="命令：cd $D && rm -rf x",
            can_remember=False,
            undetermined=("rm -rf x（cd 的目标是变量或命令替换）",),
        )
    )

    assert (
        "\x1b[31m警告：该命令里有删除或写文件的操作，"
        "但判断不了目标是不是在工作区之内，需要你确认："
        "rm -rf x（cd 的目标是变量或命令替换）\x1b[0m" in prompt
    )
    assert "工作区之外的路径" not in prompt
    assert "[3]" not in prompt


def test_interactive_approval_loops_on_invalid_input_and_returns_choice() -> None:
    outputs: list[str] = []
    inputs = iter(["bogus", "3"])

    choice = interactive_approval(
        _request(),
        read_line=lambda: next(inputs),
        write=outputs.append,
    )
    assert choice == ApprovalChoice.REMEMBER
    written = "".join(outputs)
    assert "输入无效" in written
    assert "hindsight_retain" in written


def test_interactive_approval_eof_denies() -> None:
    outputs: list[str] = []
    choice = interactive_approval(_request(), read_line=lambda: "", write=outputs.append)
    assert choice == ApprovalChoice.DENY


def test_make_approval_callback_is_non_interactive_when_not_tty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    callback = make_approval_callback()
    with pytest.raises(ApprovalUnavailableError):
        callback(_request())


def test_make_approval_callback_interactive_when_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    callback = make_approval_callback()
    assert callback is interactive_approval
