from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import wcmatch.glob as wcglob
from deepagents.middleware.filesystem import FilesystemPermission

FS_PATH_ARGS: dict[str, str] = {
    "ls": "path",
    "read_file": "file_path",
    "write_file": "file_path",
    "edit_file": "file_path",
    "delete": "file_path",
    "glob": "path",
    "grep": "path",
}
DEFAULT_ROOT_FS_TOOLS = frozenset({"ls", "glob", "grep"})
READONLY_FS_TOOLS = frozenset({"ls", "read_file", "glob", "grep"})


class WorkspaceBoundaryError(Exception):
    pass


@dataclass(frozen=True)
class WorkspaceBoundary:
    roots: tuple[Path, ...]
    readonly_roots: tuple[Path, ...] = ()

    @classmethod
    def from_paths(
        cls,
        workspace: Path,
        extra_dirs: Sequence[str | Path] = (),
        readonly_dirs: Sequence[str | Path] = (),
    ) -> WorkspaceBoundary:
        workspace_root = Path(workspace).expanduser().resolve()
        roots: list[Path] = [workspace_root]
        for raw in extra_dirs:
            resolved = _resolve_from(workspace_root, raw)
            if resolved not in roots:
                roots.append(resolved)
        readonly_roots: list[Path] = []
        for raw in readonly_dirs:
            resolved = _resolve_from(workspace_root, raw)
            if resolved not in readonly_roots:
                readonly_roots.append(resolved)
        return cls(tuple(roots), tuple(readonly_roots))

    @property
    def workspace(self) -> Path:
        return self.roots[0]

    @property
    def allowed_dirs(self) -> tuple[str, ...]:
        return tuple(str(root) for root in self.roots)

    def resolve(self, raw: str) -> Path:
        return self._resolve_against(raw, self.roots)

    def resolve_readable(self, raw: str) -> Path:
        return self._resolve_against(raw, (*self.roots, *self.readonly_roots))

    def _resolve_against(self, raw: str, roots: tuple[Path, ...]) -> Path:
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = self.workspace / path
        candidate = Path(os.path.normpath(str(path)))
        try:
            resolved = candidate.resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise WorkspaceBoundaryError(f"路径无法解析：{raw}（{exc}）") from exc
        if any(resolved.is_relative_to(root) for root in roots):
            return resolved
        allowed = "、".join(str(root) for root in roots)
        if any(candidate.is_relative_to(root) for root in roots) and candidate != resolved:
            raise WorkspaceBoundaryError(
                f"路径越界（符号链接逃逸）：{raw} 解析为 {resolved}，允许访问的目录：{allowed}"
            )
        raise WorkspaceBoundaryError(
            f"路径越界：{raw} 解析为 {resolved}，允许访问的目录：{allowed}"
        )

    def resolve_cwd(self, raw: Any) -> Path:
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            return self.workspace
        if not isinstance(raw, str):
            raise WorkspaceBoundaryError("cwd 参数无效：run_shell.cwd 必须是字符串")
        return self.resolve(raw)

    def resolve_tool_path(self, tool: str, raw: Any) -> Path:
        arg_name = FS_PATH_ARGS.get(tool)
        if arg_name is None:
            raise WorkspaceBoundaryError(f"工具 {tool} 不是文件系统工具")
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            if tool in DEFAULT_ROOT_FS_TOOLS:
                return self.workspace
            raise WorkspaceBoundaryError(f"路径参数无效：{tool} 缺少 {arg_name}")
        if not isinstance(raw, str):
            raise WorkspaceBoundaryError(f"路径参数无效：{tool}.{arg_name} 必须是字符串")
        if tool in READONLY_FS_TOOLS and self.readonly_roots:
            return self.resolve_readable(raw)
        return self.resolve(raw)

    def contains(self, path: Path) -> bool:
        return any(path.is_relative_to(root) for root in self.roots)

    def allows_tool_call(self, tool: str, args: Mapping[str, Any]) -> bool:
        if tool == "run_shell":
            try:
                self.resolve_cwd(args.get("cwd"))
            except WorkspaceBoundaryError:
                return False
            return True
        arg_name = FS_PATH_ARGS.get(tool)
        if arg_name is None:
            return True
        try:
            self.resolve_tool_path(tool, args.get(arg_name))
        except WorkspaceBoundaryError:
            return False
        return True

    def permissions(self) -> list[FilesystemPermission]:
        rules: list[FilesystemPermission] = []
        for root in self.roots:
            rules.append(
                FilesystemPermission(
                    operations=["read", "write"],
                    paths=_root_patterns(root),
                    mode="allow",
                )
            )
        for root in self.readonly_roots:
            rules.append(
                FilesystemPermission(
                    operations=["read"],
                    paths=_root_patterns(root),
                    mode="allow",
                )
            )
        rules.append(
            FilesystemPermission(
                operations=["read", "write"],
                paths=["/**"],
                mode="deny",
            )
        )
        return rules


def _resolve_from(workspace_root: Path, raw: str | Path) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = workspace_root / path
    return path.resolve()


def _root_patterns(root: Path) -> list[str]:
    root_posix = root.as_posix()
    if root_posix == "/":
        return ["/**"]
    escaped = wcglob.escape(root_posix)
    return [escaped, f"{escaped}/**"]
