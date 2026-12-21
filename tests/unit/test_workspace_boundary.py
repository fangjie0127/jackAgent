from __future__ import annotations

from pathlib import Path

import pytest
import wcmatch.glob as wcglob

from jackagent.security.paths import WorkspaceBoundary, WorkspaceBoundaryError


def test_resolve_accepts_relative_and_absolute_inside_workspace(workdir: Path) -> None:
    target = workdir / "notes.txt"
    target.write_text("hello", encoding="utf-8")
    boundary = WorkspaceBoundary.from_paths(workdir)

    assert boundary.resolve("notes.txt") == target.resolve()
    assert boundary.resolve(str(target)) == target.resolve()
    assert boundary.resolve(".") == workdir.resolve()
    assert boundary.contains(target.resolve()) is True


def test_resolve_accepts_extra_dirs_and_rejects_outside(tmp_path: Path, workdir: Path) -> None:
    extra = tmp_path / "extra"
    extra.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    boundary = WorkspaceBoundary.from_paths(workdir, [extra])

    extra_file = extra / "data.txt"
    assert boundary.resolve(str(extra_file)) == extra_file.resolve()
    assert boundary.allowed_dirs == (str(workdir.resolve()), str(extra.resolve()))

    with pytest.raises(WorkspaceBoundaryError) as exc_info:
        boundary.resolve(str(outside / "secret.txt"))
    message = str(exc_info.value)
    assert "路径越界" in message
    assert str(workdir.resolve()) in message
    assert str(extra.resolve()) in message

    with pytest.raises(WorkspaceBoundaryError):
        boundary.resolve("../outside/secret.txt")


def test_resolve_rejects_symlink_escape(tmp_path: Path, workdir: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.txt"
    secret.write_text("secret", encoding="utf-8")
    link = workdir / "link.txt"
    link.symlink_to(secret)
    boundary = WorkspaceBoundary.from_paths(workdir)

    with pytest.raises(WorkspaceBoundaryError) as exc_info:
        boundary.resolve("link.txt")
    message = str(exc_info.value)
    assert "路径越界" in message
    assert "符号链接逃逸" in message
    assert str(secret.resolve()) in message


def test_resolve_allows_symlink_target_inside_workspace(workdir: Path) -> None:
    target = workdir / "real.txt"
    target.write_text("real", encoding="utf-8")
    link = workdir / "link.txt"
    link.symlink_to(target)
    boundary = WorkspaceBoundary.from_paths(workdir)

    assert boundary.resolve("link.txt") == target.resolve()


def test_permissions_allow_roots_and_deny_everything_else(tmp_path: Path, workdir: Path) -> None:
    extra = tmp_path / "extra"
    extra.mkdir()
    boundary = WorkspaceBoundary.from_paths(workdir, [extra])
    rules = boundary.permissions()

    assert len(rules) == 3
    for rule, root in zip(rules[:2], boundary.roots, strict=True):
        root_posix = root.as_posix()
        escaped = wcglob.escape(root_posix)
        assert rule.mode == "allow"
        assert rule.operations == ["read", "write"]
        assert rule.paths == [escaped, f"{escaped}/**"]
    deny = rules[-1]
    assert deny.mode == "deny"
    assert deny.operations == ["read", "write"]
    assert deny.paths == ["/**"]


def test_resolve_tool_path_defaults_glob_and_grep_to_workspace(workdir: Path) -> None:
    boundary = WorkspaceBoundary.from_paths(workdir)
    target = workdir / "notes.txt"

    assert boundary.resolve_tool_path("ls", None) == workdir.resolve()
    assert boundary.resolve_tool_path("glob", None) == workdir.resolve()
    assert boundary.resolve_tool_path("grep", None) == workdir.resolve()
    assert boundary.resolve_tool_path("read_file", "notes.txt") == target.resolve()
    with pytest.raises(WorkspaceBoundaryError):
        boundary.resolve_tool_path("read_file", None)
    with pytest.raises(WorkspaceBoundaryError):
        boundary.resolve_tool_path("write_file", 123)
    with pytest.raises(WorkspaceBoundaryError):
        boundary.resolve_tool_path("ask_user", "x")


def test_resolve_cwd_defaults_to_workspace_and_rejects_invalid(
    tmp_path: Path, workdir: Path
) -> None:
    sub = workdir / "sub"
    sub.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    boundary = WorkspaceBoundary.from_paths(workdir)

    assert boundary.resolve_cwd(None) == workdir.resolve()
    assert boundary.resolve_cwd("   ") == workdir.resolve()
    assert boundary.resolve_cwd("sub") == sub.resolve()
    assert boundary.resolve_cwd(str(sub)) == sub.resolve()
    with pytest.raises(WorkspaceBoundaryError, match="路径越界"):
        boundary.resolve_cwd(str(outside))
    with pytest.raises(WorkspaceBoundaryError, match="cwd 参数无效"):
        boundary.resolve_cwd(123)


def test_allows_tool_call_validates_shell_cwd(tmp_path: Path, workdir: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    boundary = WorkspaceBoundary.from_paths(workdir)

    assert boundary.allows_tool_call("run_shell", {"command": "ls"}) is True
    assert boundary.allows_tool_call("run_shell", {"command": "ls", "cwd": "."}) is True
    assert boundary.allows_tool_call("run_shell", {"command": "ls", "cwd": str(outside)}) is False
    assert boundary.allows_tool_call("run_shell", {"command": "ls", "cwd": 5}) is False


def test_readonly_roots_allow_read_tools_only(tmp_path: Path, workdir: Path) -> None:
    tmp_root = tmp_path / "session-tmp"
    tmp_root.mkdir()
    output = tmp_root / "out.txt"
    output.write_text("full output", encoding="utf-8")
    boundary = WorkspaceBoundary.from_paths(workdir, readonly_dirs=(tmp_root,))

    assert boundary.resolve_tool_path("read_file", str(output)) == output.resolve()
    assert boundary.resolve_tool_path("ls", str(tmp_root)) == tmp_root.resolve()
    for tool in ("write_file", "edit_file", "delete"):
        with pytest.raises(WorkspaceBoundaryError, match="路径越界"):
            boundary.resolve_tool_path(tool, str(tmp_root / "new.txt"))
    with pytest.raises(WorkspaceBoundaryError, match="路径越界"):
        boundary.resolve(str(output))
    with pytest.raises(WorkspaceBoundaryError, match="路径越界"):
        boundary.resolve_cwd(str(tmp_root))
    assert boundary.allowed_dirs == (str(workdir.resolve()),)


def test_permissions_include_readonly_allow_rules_before_deny(
    tmp_path: Path, workdir: Path
) -> None:
    tmp_root = tmp_path / "session-tmp"
    tmp_root.mkdir()
    boundary = WorkspaceBoundary.from_paths(workdir, readonly_dirs=(tmp_root,))
    rules = boundary.permissions()

    assert len(rules) == 3
    readonly_rule = rules[1]
    escaped = wcglob.escape(tmp_root.resolve().as_posix())
    assert readonly_rule.mode == "allow"
    assert readonly_rule.operations == ["read"]
    assert readonly_rule.paths == [escaped, f"{escaped}/**"]
    assert rules[-1].mode == "deny"
