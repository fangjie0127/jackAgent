from __future__ import annotations

import pytest

from jackagent.config import Config, ConfigError
from jackagent.tools import registry as registry_module
from jackagent.tools.registry import TOOL_CATALOG, RiskLevel, ToolMeta, ToolRegistry


def test_catalog_order_and_risks() -> None:
    assert [(meta.group, meta.name, meta.risk) for meta in TOOL_CATALOG] == [
        ("fs", "ls", RiskLevel.READONLY),
        ("fs", "read_file", RiskLevel.READONLY),
        ("fs", "write_file", RiskLevel.WRITE),
        ("fs", "edit_file", RiskLevel.WRITE),
        ("fs", "delete", RiskLevel.WRITE),
        ("fs", "glob", RiskLevel.READONLY),
        ("fs", "grep", RiskLevel.READONLY),
        ("shell", "run_shell", RiskLevel.EXEC),
        ("office", "office_view", RiskLevel.READONLY),
        ("office", "office_query", RiskLevel.READONLY),
        ("office", "office_validate", RiskLevel.READONLY),
        ("office", "office_render", RiskLevel.READONLY),
        ("office", "office_help", RiskLevel.READONLY),
        ("office", "office_create", RiskLevel.WRITE),
        ("office", "office_edit", RiskLevel.WRITE),
        ("image", "view_image", RiskLevel.READONLY),
        ("todo", "write_todos", RiskLevel.READONLY),
        ("ask_user", "ask_user", RiskLevel.READONLY),
        ("memory", "hindsight_recall", RiskLevel.READONLY),
        ("memory", "hindsight_reflect", RiskLevel.READONLY),
        ("memory", "hindsight_retain", RiskLevel.WRITE),
        ("subagent", "task", RiskLevel.EXEC),
        ("web", "web_search", RiskLevel.NETWORK),
        ("web", "web_fetch", RiskLevel.NETWORK),
    ]


def test_resolve_default_config_enables_all_catalog_tools() -> None:
    registry = ToolRegistry.resolve(
        Config(),
        memory_available=True,
        office_available=True,
        web_available=True,
    )
    assert registry.enabled_names() == [
        meta.name for meta in TOOL_CATALOG if meta.name != "view_image"
    ]
    assert registry.is_enabled("view_image") is False
    assert all(entry.enabled for entry in registry.entries() if entry.meta.name != "view_image")


def test_resolve_gates_view_image_on_supports_vision() -> None:
    vision_config = Config.model_validate({"model": {"supports_vision": True}})
    registry = ToolRegistry.resolve(
        vision_config,
        memory_available=True,
        office_available=True,
        web_available=True,
    )
    assert registry.enabled_names() == [meta.name for meta in TOOL_CATALOG]
    assert registry.enabled_names("image") == ["view_image"]
    assert registry.is_enabled("view_image") is True
    assert registry.risk("view_image") == RiskLevel.READONLY

    readonly_config = Config.model_validate(
        {"model": {"supports_vision": True}, "agent": {"approval": "readonly"}}
    )
    readonly_registry = ToolRegistry.resolve(
        readonly_config,
        memory_available=True,
        office_available=True,
        web_available=True,
    )
    assert readonly_registry.is_enabled("view_image") is True


def test_resolve_disables_memory_group_when_memory_unavailable() -> None:
    registry = ToolRegistry.resolve(Config(), memory_available=False, office_available=True)
    assert registry.enabled_names("memory") == []
    assert registry.is_enabled("hindsight_recall") is False
    assert registry.is_enabled("hindsight_retain") is False
    assert registry.is_enabled("read_file") is True
    assert registry.risk("hindsight_retain") == RiskLevel.WRITE


def test_resolve_disables_office_group_when_office_unavailable() -> None:
    registry = ToolRegistry.resolve(Config(), memory_available=True, office_available=False)
    assert registry.enabled_names("office") == []
    assert registry.is_enabled("office_view") is False
    assert registry.is_enabled("office_help") is False
    assert registry.is_enabled("read_file") is True
    assert registry.is_enabled("hindsight_recall") is True


def test_resolve_enables_office_group_when_office_available() -> None:
    registry = ToolRegistry.resolve(Config(), memory_available=False, office_available=True)
    assert registry.enabled_names("office") == [
        "office_view",
        "office_query",
        "office_validate",
        "office_render",
        "office_help",
        "office_create",
        "office_edit",
    ]
    assert registry.risk("office_create") == RiskLevel.WRITE
    assert registry.risk("office_edit") == RiskLevel.WRITE
    assert registry.is_enabled("hindsight_recall") is False


def test_resolve_respects_disabled_groups_and_keeps_disabled_entries() -> None:
    config = Config.model_validate({"tools": {"enabled": ["ask_user"]}})
    registry = ToolRegistry.resolve(config, memory_available=True, office_available=True)
    assert registry.enabled_names() == ["ask_user"]
    assert registry.enabled_names("fs") == []
    assert registry.is_enabled("ls") is False
    assert registry.meta("ls") is not None
    assert len(registry.entries()) == len(TOOL_CATALOG)


def test_resolve_readonly_policy_hides_write_tool() -> None:
    config = Config.model_validate({"agent": {"approval": "readonly"}})
    registry = ToolRegistry.resolve(config, memory_available=True, office_available=True)
    assert registry.is_enabled("hindsight_retain") is False
    assert registry.is_enabled("hindsight_recall") is True
    assert registry.enabled_names("memory") == ["hindsight_recall", "hindsight_reflect"]
    assert "hindsight_retain" not in registry.enabled_names()
    assert registry.enabled_names("fs") == ["ls", "read_file", "glob", "grep"]
    assert registry.enabled_names("office") == [
        "office_view",
        "office_query",
        "office_validate",
        "office_render",
        "office_help",
    ]
    for name in (
        "write_file",
        "edit_file",
        "delete",
        "run_shell",
        "office_create",
        "office_edit",
        "task",
    ):
        assert registry.is_enabled(name) is False


def test_enabled_names_filters_by_group() -> None:
    registry = ToolRegistry.resolve(
        Config(),
        memory_available=True,
        office_available=True,
        web_available=True,
    )
    assert registry.enabled_names("fs") == [
        "ls",
        "read_file",
        "write_file",
        "edit_file",
        "delete",
        "glob",
        "grep",
    ]
    assert registry.enabled_names("ask_user") == ["ask_user"]
    assert registry.enabled_names("subagent") == ["task"]
    assert registry.enabled_names("web") == ["web_search", "web_fetch"]
    assert registry.enabled_names("missing") == []


def test_resolve_gates_web_group_on_backend_availability() -> None:
    registry = ToolRegistry.resolve(
        Config(),
        memory_available=True,
        office_available=True,
        web_available=False,
    )
    assert registry.enabled_names("web") == []
    assert registry.is_enabled("web_search") is False
    assert registry.is_enabled("web_fetch") is False
    assert registry.risk("web_search") == RiskLevel.NETWORK
    assert registry.risk("web_fetch") == RiskLevel.NETWORK

    available = ToolRegistry.resolve(
        Config(),
        memory_available=True,
        office_available=True,
        web_available=True,
    )
    assert available.enabled_names("web") == ["web_search", "web_fetch"]

    readonly_config = Config.model_validate({"agent": {"approval": "readonly"}})
    readonly_registry = ToolRegistry.resolve(
        readonly_config,
        memory_available=True,
        office_available=True,
        web_available=True,
    )
    assert readonly_registry.enabled_names("web") == []


def test_unknown_tool_defaults_to_readonly_and_disabled() -> None:
    registry = ToolRegistry.resolve(Config(), memory_available=True, office_available=True)
    assert registry.meta("unknown") is None
    assert registry.risk("unknown") == RiskLevel.READONLY
    assert registry.is_enabled("unknown") is False


def test_resolve_rejects_duplicate_catalog_names(monkeypatch: pytest.MonkeyPatch) -> None:
    duplicate = (*TOOL_CATALOG, ToolMeta("ls", "fs", RiskLevel.READONLY, "重复工具"))
    monkeypatch.setattr(registry_module, "TOOL_CATALOG", duplicate)

    with pytest.raises(ConfigError, match="重复工具名：ls"):
        ToolRegistry.resolve(Config(), memory_available=True, office_available=True)


def test_resolve_rejects_fs_catalog_mismatch(monkeypatch: pytest.MonkeyPatch) -> None:
    updated = tuple(
        ToolMeta(
            "ls_bad" if meta.name == "ls" else meta.name,
            meta.group,
            meta.risk,
            meta.description,
        )
        for meta in TOOL_CATALOG
    )
    monkeypatch.setattr(registry_module, "TOOL_CATALOG", updated)

    with pytest.raises(ConfigError, match="fs 工具名不一致"):
        ToolRegistry.resolve(Config(), memory_available=True, office_available=True)


def test_resolve_rejects_todo_catalog_mismatch(monkeypatch: pytest.MonkeyPatch) -> None:
    updated = tuple(
        ToolMeta(
            "write_todo" if meta.name == "write_todos" else meta.name,
            meta.group,
            meta.risk,
            meta.description,
        )
        for meta in TOOL_CATALOG
    )
    monkeypatch.setattr(registry_module, "TOOL_CATALOG", updated)

    with pytest.raises(ConfigError, match="todo 工具名不一致"):
        ToolRegistry.resolve(Config(), memory_available=True, office_available=True)


def test_validate_group_tools_reports_missing_and_extra() -> None:
    registry = ToolRegistry.resolve(Config(), memory_available=True, office_available=True)
    registry.validate_group_tools("shell", ["run_shell"])

    with pytest.raises(ConfigError) as exc_info:
        registry.validate_group_tools("shell", ["shell_exec"])

    message = str(exc_info.value)
    assert "工具注册不一致（分组 shell）" in message
    assert "catalog 缺少实现：run_shell" in message
    assert "实现未登记到 catalog：shell_exec" in message


def _mcp_metas() -> list[ToolMeta]:
    return [
        ToolMeta("mcp__echo__echo", "mcp", RiskLevel.WRITE, "echo"),
        ToolMeta("mcp__echo__read", "mcp", RiskLevel.READONLY, "read"),
        ToolMeta("mcp__echo__run", "mcp", RiskLevel.EXEC, "run"),
        ToolMeta("mcp__echo__fetch", "mcp", RiskLevel.NETWORK, "fetch"),
    ]


def test_resolve_appends_mcp_tools_with_group_and_risk() -> None:
    registry = ToolRegistry.resolve(
        Config(),
        memory_available=True,
        office_available=True,
        mcp_tools=_mcp_metas(),
    )
    assert [entry.meta.name for entry in registry.entries()][-4:] == [
        "mcp__echo__echo",
        "mcp__echo__read",
        "mcp__echo__run",
        "mcp__echo__fetch",
    ]
    assert registry.enabled_names("mcp") == [
        "mcp__echo__echo",
        "mcp__echo__read",
        "mcp__echo__run",
        "mcp__echo__fetch",
    ]
    assert registry.meta("mcp__echo__echo") == ToolMeta(
        "mcp__echo__echo", "mcp", RiskLevel.WRITE, "echo"
    )
    assert registry.risk("mcp__echo__run") == RiskLevel.EXEC
    assert registry.risk("mcp__echo__fetch") == RiskLevel.NETWORK


def test_resolve_readonly_policy_hides_non_readonly_mcp_tools() -> None:
    config = Config.model_validate({"agent": {"approval": "readonly"}})
    registry = ToolRegistry.resolve(
        config,
        memory_available=True,
        office_available=True,
        mcp_tools=_mcp_metas(),
    )
    assert registry.enabled_names("mcp") == ["mcp__echo__read"]
    assert registry.is_enabled("mcp__echo__echo") is False
    assert registry.is_enabled("mcp__echo__run") is False
    assert registry.is_enabled("mcp__echo__fetch") is False


def test_resolve_disables_mcp_group_when_not_enabled() -> None:
    config = Config.model_validate({"tools": {"enabled": ["fs"]}})
    registry = ToolRegistry.resolve(
        config,
        memory_available=True,
        office_available=True,
        mcp_tools=_mcp_metas(),
    )
    assert registry.enabled_names("mcp") == []
    assert registry.is_enabled("mcp__echo__read") is False
    assert registry.meta("mcp__echo__read") is not None


def test_resolve_rejects_mcp_tool_name_colliding_with_catalog() -> None:
    with pytest.raises(ConfigError, match="工具名与 catalog 冲突：ls"):
        ToolRegistry.resolve(
            Config(),
            memory_available=True,
            office_available=True,
            mcp_tools=[ToolMeta("ls", "mcp", RiskLevel.READONLY, "冲突")],
        )


def test_resolve_rejects_duplicate_mcp_tool_names() -> None:
    metas = [
        ToolMeta("mcp__echo__dup", "mcp", RiskLevel.READONLY, "第一个"),
        ToolMeta("mcp__echo__dup", "mcp", RiskLevel.WRITE, "第二个"),
    ]
    with pytest.raises(ConfigError, match="工具名重复：mcp__echo__dup"):
        ToolRegistry.resolve(
            Config(),
            memory_available=True,
            office_available=True,
            mcp_tools=metas,
        )


def test_resolve_rejects_extra_tool_with_non_mcp_group() -> None:
    with pytest.raises(ConfigError, match="额外工具分组必须为 mcp：bad_tool"):
        ToolRegistry.resolve(
            Config(),
            memory_available=True,
            office_available=True,
            mcp_tools=[ToolMeta("bad_tool", "fs", RiskLevel.READONLY, "分组错误")],
        )
