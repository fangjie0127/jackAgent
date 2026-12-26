from __future__ import annotations

from pathlib import Path

import pytest

from jackagent.security.trust import ConfigChange, ProjectTrust, TrustChoice, TrustStatus
from jackagent.ui.trust import (
    format_config_changes,
    format_trust_prompt,
    interactive_trust_confirmation,
    parse_trust_choice,
)

CHANGES = (
    ConfigChange("agent.approval", "ask", "auto", "审批策略变化，决定工具调用是否逐次询问"),
    ConfigChange("model.name", "deepseek-chat", "project-model", "模型调用参数变化"),
    ConfigChange("tools.enabled", None, ["fs"], "启用的工具分组变化"),
    ConfigChange("memory.bank", "auto", "team", ""),
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", TrustChoice.DISTRUST),
        ("\n", TrustChoice.DISTRUST),
        ("1", TrustChoice.DISTRUST),
        ("n", TrustChoice.DISTRUST),
        ("不信任", TrustChoice.DISTRUST),
        ("2", TrustChoice.THIS_RUN),
        ("信任仅本次", TrustChoice.THIS_RUN),
        ("3", TrustChoice.REMEMBER),
        ("remember", TrustChoice.REMEMBER),
        ("信任并记住", TrustChoice.REMEMBER),
        ("4", None),
        ("allow", None),
    ],
)
def test_parse_trust_choice_maps_numbers_words_and_enter_default(
    text: str, expected: TrustChoice | None
) -> None:
    assert parse_trust_choice(text) == expected


def test_format_trust_prompt_shows_path_status_changes_and_options() -> None:
    trust = ProjectTrust(Path("/p/.jackagent/config.toml"), TrustStatus.UNTRUSTED)

    prompt = format_trust_prompt(trust, CHANGES, cli_overrides=None)

    assert "[项目配置] 发现项目级配置，加载前需要确认：" in prompt
    assert "路径：/p/.jackagent/config.toml" in prompt
    assert "状态：尚未信任。" in prompt
    assert "相对「全局配置 + 默认值」的变化（敏感值已脱敏）：" in prompt
    assert "  agent.approval: ask → auto（审批策略变化，决定工具调用是否逐次询问）" in prompt
    assert "  model.name: deepseek-chat → project-model" in prompt
    assert '  tools.enabled: （未设置） → ["fs"]' in prompt
    assert "  memory.bank: auto → team" in prompt
    assert "不信任：本次忽略项目配置，只使用全局配置与默认值。" in prompt
    assert "请选择：[1] 不信任（默认，回车）  [2] 信任仅本次  [3] 信任并记住" in prompt
    assert prompt.endswith("> ")


def test_format_trust_prompt_marks_changed_project_config() -> None:
    trust = ProjectTrust(Path("/p/config.toml"), TrustStatus.CHANGED, "2026-01-01T00:00:00+00:00")

    prompt = format_trust_prompt(trust, (), cli_overrides=None)

    assert (
        "状态：上次信任后改过（上次信任时间 2026-01-01T00:00:00+00:00），需要重新确认。" in prompt
    )
    assert "与「全局配置 + 默认值」没有差异。" in prompt


def test_config_changes_count_command_line_values_in_the_baseline() -> None:
    overrides = {"agent": {"approval": "auto"}}
    trust = ProjectTrust(Path("/p/config.toml"), TrustStatus.UNTRUSTED)

    assert format_config_changes((), cli_overrides=overrides) == [
        "与「全局配置 + 默认值 + 命令行参数」没有差异。"
    ]
    assert format_config_changes((), cli_overrides=None) == ["与「全局配置 + 默认值」没有差异。"]
    titled = format_config_changes(CHANGES, cli_overrides=overrides)
    assert titled[0] == "相对「全局配置 + 默认值 + 命令行参数」的变化（敏感值已脱敏）："
    assert titled[1:] == format_config_changes(CHANGES, cli_overrides=None)[1:]
    prompt = format_trust_prompt(trust, CHANGES, cli_overrides=overrides)
    assert titled[0] in prompt
    assert "「全局配置 + 默认值」" not in prompt


def test_format_config_changes_renders_bool_and_list_values() -> None:
    lines = format_config_changes(
        (
            ConfigChange("model.supports_vision", False, True, ""),
            ConfigChange("mcp.servers.echo.args", None, ["-m", "x"], ""),
        ),
        cli_overrides=None,
    )

    assert lines[1:] == [
        "  model.supports_vision: false → true",
        '  mcp.servers.echo.args: （未设置） → ["-m", "x"]',
    ]


def test_interactive_trust_confirmation_loops_on_invalid_input() -> None:
    outputs: list[str] = []
    inputs = iter(["bogus", "2"])

    choice = interactive_trust_confirmation(
        ProjectTrust(Path("/p/config.toml"), TrustStatus.UNTRUSTED),
        CHANGES,
        cli_overrides=None,
        read_line=lambda: next(inputs),
        write=outputs.append,
    )

    assert choice is TrustChoice.THIS_RUN
    written = "".join(outputs)
    assert "输入无效，请输入 1、2 或 3（直接回车视为不信任）。" in written


def test_interactive_trust_confirmation_eof_and_enter_mean_distrust() -> None:
    trust = ProjectTrust(Path("/p/config.toml"), TrustStatus.UNTRUSTED)
    written: list[str] = []
    write = written.append
    assert (
        interactive_trust_confirmation(
            trust, (), cli_overrides=None, read_line=lambda: "", write=write
        )
        is TrustChoice.DISTRUST
    )
    assert (
        interactive_trust_confirmation(
            trust, (), cli_overrides=None, read_line=lambda: "\n", write=write
        )
        is TrustChoice.DISTRUST
    )
    assert len(written) == 2
