from __future__ import annotations

from jackagent.config import Config
from jackagent.tools.registry import TOOL_CATALOG, RiskLevel, ToolRegistry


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
    ]


def test_resolve_default_config_enables_all_catalog_tools() -> None:
    registry = ToolRegistry.resolve(Config(), memory_available=True, office_available=True)
    assert registry.enabled_names() == [
        meta.name for meta in TOOL_CATALOG if meta.name != "view_image"
    ]
    assert registry.is_enabled("view_image") is False
    assert all(
        entry.enabled for entry in registry.entries() if entry.meta.name != "view_image"
    )


def test_resolve_gates_view_image_on_supports_vision() -> None:
    vision_config = Config.model_validate({"model": {"supports_vision": True}})
    registry = ToolRegistry.resolve(vision_config, memory_available=True, office_available=True)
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
    for name in ("write_file", "edit_file", "delete", "run_shell", "office_create", "office_edit"):
        assert registry.is_enabled(name) is False


def test_enabled_names_filters_by_group() -> None:
    registry = ToolRegistry.resolve(Config(), memory_available=True, office_available=True)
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
    assert registry.enabled_names("missing") == []


def test_unknown_tool_defaults_to_readonly_and_disabled() -> None:
    registry = ToolRegistry.resolve(Config(), memory_available=True, office_available=True)
    assert registry.meta("unknown") is None
    assert registry.risk("unknown") == RiskLevel.READONLY
    assert registry.is_enabled("unknown") is False
