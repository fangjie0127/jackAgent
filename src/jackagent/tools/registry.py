from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from jackagent.config import Config, ConfigError
from jackagent.security.paths import FS_PATH_ARGS

TODO_TOOL_NAMES = frozenset({"write_todos"})
SUBAGENT_TOOL_NAMES = frozenset({"task"})
WEB_TOOL_NAMES = frozenset({"web_search", "web_fetch"})


class RiskLevel(StrEnum):
    READONLY = "readonly"
    WRITE = "write"
    EXEC = "exec"
    NETWORK = "network"


@dataclass(frozen=True)
class ToolMeta:
    name: str
    group: str
    risk: RiskLevel
    description: str


@dataclass(frozen=True)
class ToolEntry:
    meta: ToolMeta
    enabled: bool


TOOL_CATALOG: tuple[ToolMeta, ...] = (
    ToolMeta("ls", "fs", RiskLevel.READONLY, "列出工作区目录内容"),
    ToolMeta("read_file", "fs", RiskLevel.READONLY, "读取工作区文件内容"),
    ToolMeta("write_file", "fs", RiskLevel.WRITE, "写入工作区文件"),
    ToolMeta("edit_file", "fs", RiskLevel.WRITE, "编辑工作区文件"),
    ToolMeta("delete", "fs", RiskLevel.WRITE, "删除工作区文件"),
    ToolMeta("glob", "fs", RiskLevel.READONLY, "按模式查找工作区文件"),
    ToolMeta("grep", "fs", RiskLevel.READONLY, "在工作区文件中搜索文本"),
    ToolMeta("run_shell", "shell", RiskLevel.EXEC, "在工作区执行 shell 命令"),
    ToolMeta("office_view", "office", RiskLevel.READONLY, "读取 Office 文档或 PDF 内容"),
    ToolMeta("office_query", "office", RiskLevel.READONLY, "按路径或选择器精确查询 Office 文档"),
    ToolMeta("office_validate", "office", RiskLevel.READONLY, "校验 Office 文档合法性"),
    ToolMeta(
        "office_render",
        "office",
        RiskLevel.READONLY,
        "将 Office 文档渲染为 HTML 并写入会话临时目录",
    ),
    ToolMeta("office_help", "office", RiskLevel.READONLY, "查询 OfficeCLI 命令用法与参数说明"),
    ToolMeta("office_create", "office", RiskLevel.WRITE, "在工作区创建空白 Office 文档"),
    ToolMeta("office_edit", "office", RiskLevel.WRITE, "按白名单子命令编辑 Office 文档"),
    ToolMeta("view_image", "image", RiskLevel.READONLY, "查看本地图片以进行视觉检查"),
    ToolMeta("write_todos", "todo", RiskLevel.READONLY, "维护任务清单并展示进度"),
    ToolMeta("ask_user", "ask_user", RiskLevel.READONLY, "向用户提出澄清问题"),
    ToolMeta("hindsight_recall", "memory", RiskLevel.READONLY, "检索长期记忆"),
    ToolMeta("hindsight_reflect", "memory", RiskLevel.READONLY, "基于长期记忆归纳回答"),
    ToolMeta("hindsight_retain", "memory", RiskLevel.WRITE, "向长期记忆写入内容"),
    ToolMeta("task", "subagent", RiskLevel.EXEC, "委派子 Agent 执行独立任务"),
    ToolMeta("web_search", "web", RiskLevel.NETWORK, "使用配置的搜索后端搜索网页"),
    ToolMeta("web_fetch", "web", RiskLevel.NETWORK, "抓取网页并转换为可读文本"),
)


class ToolRegistry:
    def __init__(self, entries: Sequence[ToolEntry]) -> None:
        self._entries = tuple(entries)
        self._by_name = {entry.meta.name: entry for entry in self._entries}

    @classmethod
    def resolve(
        cls,
        config: Config,
        *,
        memory_available: bool,
        office_available: bool,
        mcp_tools: Sequence[ToolMeta] = (),
        web_available: bool = False,
    ) -> ToolRegistry:
        _validate_catalog()
        catalog_names = {meta.name for meta in TOOL_CATALOG}
        extra_names: set[str] = set()
        for meta in mcp_tools:
            if meta.group != "mcp":
                raise ConfigError(f"额外工具分组必须为 mcp：{meta.name}（分组 {meta.group}）")
            if meta.name in catalog_names:
                raise ConfigError(f"工具名与 catalog 冲突：{meta.name}")
            if meta.name in extra_names:
                raise ConfigError(f"工具名重复：{meta.name}")
            extra_names.add(meta.name)
        enabled_groups = set(config.tools.enabled)
        readonly_only = config.agent.approval == "readonly"
        entries: list[ToolEntry] = []
        for meta in TOOL_CATALOG:
            enabled = (
                meta.group in enabled_groups
                and (not readonly_only or meta.risk == RiskLevel.READONLY)
                and (meta.group != "memory" or memory_available)
                and (meta.group != "office" or office_available)
                and (meta.group != "image" or config.model.supports_vision)
                and (meta.group != "web" or web_available)
            )
            entries.append(ToolEntry(meta=meta, enabled=enabled))
        for meta in mcp_tools:
            enabled = meta.group in enabled_groups and (
                not readonly_only or meta.risk == RiskLevel.READONLY
            )
            entries.append(ToolEntry(meta=meta, enabled=enabled))
        return cls(entries)

    def entries(self) -> tuple[ToolEntry, ...]:
        return self._entries

    def meta(self, name: str) -> ToolMeta | None:
        entry = self._by_name.get(name)
        return None if entry is None else entry.meta

    def risk(self, name: str) -> RiskLevel:
        meta = self.meta(name)
        return RiskLevel.READONLY if meta is None else meta.risk

    def is_enabled(self, name: str) -> bool:
        entry = self._by_name.get(name)
        return False if entry is None else entry.enabled

    def enabled_names(self, group: str | None = None) -> list[str]:
        return [
            entry.meta.name
            for entry in self._entries
            if entry.enabled and (group is None or entry.meta.group == group)
        ]

    def validate_group_tools(self, group: str, actual_names: Sequence[str]) -> None:
        expected = {entry.meta.name for entry in self._entries if entry.meta.group == group}
        actual = set(actual_names)
        if expected == actual:
            return
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        details: list[str] = []
        if missing:
            details.append(f"catalog 缺少实现：{'、'.join(missing)}")
        if extra:
            details.append(f"实现未登记到 catalog：{'、'.join(extra)}")
        raise ConfigError(f"工具注册不一致（分组 {group}）：{'；'.join(details)}")


def _validate_catalog() -> None:
    names = [meta.name for meta in TOOL_CATALOG]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise ConfigError(f"工具 catalog 存在重复工具名：{'、'.join(duplicates)}")
    fs_names = {meta.name for meta in TOOL_CATALOG if meta.group == "fs"}
    if fs_names != set(FS_PATH_ARGS):
        missing = sorted(fs_names - set(FS_PATH_ARGS))
        extra = sorted(set(FS_PATH_ARGS) - fs_names)
        details: list[str] = []
        if missing:
            details.append(f"FS_PATH_ARGS 缺少：{'、'.join(missing)}")
        if extra:
            details.append(f"catalog 缺少：{'、'.join(extra)}")
        raise ConfigError(f"fs 工具名不一致：{'；'.join(details)}")
    todo_names = {meta.name for meta in TOOL_CATALOG if meta.group == "todo"}
    if todo_names != TODO_TOOL_NAMES:
        raise ConfigError(
            f"todo 工具名不一致：期望 {'、'.join(sorted(TODO_TOOL_NAMES))}，"
            f"实际 {'、'.join(sorted(todo_names)) or '无'}"
        )
    subagent_names = {meta.name for meta in TOOL_CATALOG if meta.group == "subagent"}
    if subagent_names != SUBAGENT_TOOL_NAMES:
        raise ConfigError(
            f"subagent 工具名不一致：期望 {'、'.join(sorted(SUBAGENT_TOOL_NAMES))}，"
            f"实际 {'、'.join(sorted(subagent_names)) or '无'}"
        )
    web_names = {meta.name for meta in TOOL_CATALOG if meta.group == "web"}
    if web_names != WEB_TOOL_NAMES:
        raise ConfigError(
            f"web 工具名不一致：期望 {'、'.join(sorted(WEB_TOOL_NAMES))}，"
            f"实际 {'、'.join(sorted(web_names)) or '无'}"
        )
