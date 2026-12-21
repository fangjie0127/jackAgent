from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from jackagent.config import Config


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
    ) -> ToolRegistry:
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
