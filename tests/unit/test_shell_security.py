from __future__ import annotations

import shlex
from pathlib import Path

import pytest

from jackagent.security.paths import WorkspaceBoundary
from jackagent.security.policy import ApprovalAction, ApprovalPolicy, ApprovalPolicyEngine
from jackagent.security.shell import (
    INTERPRETER_PROGRAMS,
    LogicalLine,
    ShellThreat,
    is_interpreter,
    is_operator,
    logical_lines,
    rememberable_command,
    shell_threat,
    shell_tokens,
)
from jackagent.tools.registry import RiskLevel

OUTSIDE_CASES: tuple[tuple[str, str], ...] = (
    ("rm -rf {out}/cache", "{out}/cache"),
    ("rm -rf {out}/a {out}/a", "{out}/a"),
    ("mv a.txt {out}/b.txt", "{out}/b.txt"),
    ("mv {out}/a.txt b.txt", "{out}/a.txt"),
    ("mv {out}/a.txt {out}/b.txt", "{out}/a.txt|{out}/b.txt"),
    ("mv -t {out} a.txt", "{out}"),
    ("rmdir {out}/empty", "{out}/empty"),
    ("echo hi > {out}/out.txt", "{out}/out.txt"),
    ("echo hi >>{out}/out.txt", "{out}/out.txt"),
    ("cmd >| {out}/out.txt", "{out}/out.txt"),
    ("cmd <> {out}/out.txt", "{out}/out.txt"),
    ("cmd &> {out}/out.txt", "{out}/out.txt"),
    ("cmd &>> {out}/out.txt", "{out}/out.txt"),
    ("cmd 2>{out}/err.log", "{out}/err.log"),
    ("> {out}/truncated", "{out}/truncated"),
    ("/bin/rm -rf {out}/x", "{out}/x"),
    ("exec rm -rf {out}/x", "{out}/x"),
    ("command rm -rf {out}/x", "{out}/x"),
    ("time rm -rf {out}/x", "{out}/x"),
    ("nohup mv a.txt {out}/", "{out}"),
    ("touch ok && mv a {out}/a", "{out}/a"),
    ("rm -rf {out}/a | grep x", "{out}/a"),
    ("echo start\nmv a.txt {out}/b\necho done", "{out}/b"),
    ("rm -rf ~/cache/*", "{home}/cache/*"),
    ("echo x >~/notes.txt", "{home}/notes.txt"),
    ('rm -rf "$HOME"', "{home}"),
    ("rm -rf ${{HOME}}/.cache", "{home}/.cache"),
    ("FOO=1 rm -rf {out}/x", "{out}/x"),
    ("LANG=C LC_ALL=C rm -rf {out}/x", "{out}/x"),
    ("env rm -rf {out}/x", "{out}/x"),
    ("/usr/bin/env -i FOO=1 rm -rf {out}/x", "{out}/x"),
    ("env -u FOO rm -rf {out}/x", "{out}/x"),
    ("nohup -k rm -rf {out}/x", "{out}/x"),
    ("! rm -rf {out}/x", "{out}/x"),
    ("{{ rm -rf {out}/x; }}", "{out}/x"),
    ("if true; then rm -rf {out}/x; fi", "{out}/x"),
    ("rm -rf \\\n  {out}/x", "{out}/x"),
    ("exec > {out}/out.log", "{out}/out.log"),
    ("exec 2> {out}/err.log", "{out}/err.log"),
    ("cat <<< hi\nrm -rf {out}/x", "{out}/x"),
    ("cat <<A <<B\nbody\nA\nbody\nB\nrm -rf {out}/x", "{out}/x"),
    ("RM -rf {out}/x", "{out}/x"),
    ("/usr/bin/Mv a.txt {out}/b", "{out}/b"),
    ("cat <(rm -rf {out}/x)", "{out}/x"),
    ("cmd >(cat > {out}/f)", "{out}/f"),
    ("mv --target-directory={out} a", "{out}"),
    ("mv -t{out} a", "{out}"),
    ("echo foo#bar; rm -rf {out}/x", "{out}/x"),
    ("echo a#b && rm -rf {out}/x", "{out}/x"),
    ("time -f %e rm -rf {out}/x", "{out}/x"),
    ("time --format=%e rm -rf {out}/x", "{out}/x"),
    ("time -o timing.txt rm -rf {out}/x", "{out}/x"),
    ("command -p rm -rf {out}/x", "{out}/x"),
    ("command -- rm -rf {out}/x", "{out}/x"),
    ("env --chdir=/tmp rm -rf {out}/x", "{out}/x"),
    ("env --debug rm -rf {out}/x", "{out}/x"),
    ("cd {out} && rm -rf x", "{out}/x"),
    ("cd {out}\nrm -rf ./x", "{out}/x"),
    ("(cd {out} && rm -rf x)", "{out}/x"),
    ("{{ cd {out}; }}; rm -rf x", "{out}/x"),
    ("pushd {out} && rm -rf x", "{out}/x"),
    ("env -C {out} rm -rf {out}/x", "{out}/x"),
    ("echo x | tee -a {out}/log.txt", "{out}/log.txt"),
    ('echo "$(rm -rf {out}/x)"', "{out}/x"),
    ("echo `rm -rf {out}/x`", "{out}/x"),
    ("popd\nrm -rf {out}/x", "{out}/x"),
)

# 目录或目标判断不了、但带删除或写入的命令：需要审批。
UNDETERMINED_COMMANDS: tuple[str, ...] = (
    'rm -rf "a',
    "cat <<(rm -rf /outside)",
    "diff <(a)<(rm -rf /outside)",
    "env -S 'rm -rf /outside'",
    "rm -rf $UNKNOWN/x",
    "for f in a b; do rm -rf $f; done",
)

# 不在拦截范围内的写法（第 9 条 e）：保持不判。eval 与 shell -c 的字面量代码见第 19 条表格。
UNJUDGED_COMMANDS: tuple[str, ...] = (
    "echo 'unbalanced",
    "python -c 'import os; os.remove(\"/outside/x\")'",
    "find /outside -delete",
    "find . -name x -exec rm -rf {} +",
    "xargs rm -rf /outside",
    "busybox rm -rf /outside",
    "cp a /outside/b",
    "dd if=/dev/zero of=/outside/x",
    "truncate -s 0 /outside/x",
    "sed -i '' a.txt",
    "ln -s a /outside/l",
    "tar -cf /outside/a.tgz .",
    "curl -o /outside/x http://example.com",
    "git config --global user.name x",
    "cat > out.sh <<'EOF'\nrm -rf /outside\nEOF",
    "cat <<EOF\nunterminated\nrm -rf /outside",
)


@pytest.fixture
def boundary(workdir: Path) -> WorkspaceBoundary:
    return WorkspaceBoundary.from_paths(workdir)


@pytest.fixture
def outside(workdir: Path) -> Path:
    path = workdir.parent / "outside"
    path.mkdir(exist_ok=True)
    return path


def _targets(workdir: Path, boundary: WorkspaceBoundary, command: str) -> tuple[Path, ...]:
    return shell_threat(command, cwd=workdir, boundary=boundary).outside


def _undetermined(workdir: Path, boundary: WorkspaceBoundary, command: str) -> tuple[str, ...]:
    return shell_threat(command, cwd=workdir, boundary=boundary).undetermined


def test_shell_tokens_splits_operators_and_reports_unparseable_commands() -> None:
    assert shell_tokens("echo hi >/tmp/out.txt 2>&1") == [
        "echo",
        "hi",
        ">",
        "/tmp/out.txt",
        "2",
        ">&",
        "1",
    ]
    assert shell_tokens("rm -rf 'a b'") == ["rm", "-rf", "a b"]
    assert shell_tokens("cat <<-'EOF'") == ["cat", "<<", "-EOF"]
    assert shell_tokens("echo 'unbalanced") is None
    assert shell_tokens("echo foo#bar; rm -rf x") == ["echo", "foo#bar", ";", "rm", "-rf", "x"]
    assert is_operator(">>") is True
    assert is_operator(">") is True
    assert is_operator("a>b") is False
    assert is_operator("") is False


def test_logical_lines_split_only_outside_quotes() -> None:
    command = 'echo \'a\nb\' "c\nd" "it\'s"\nrm x\n'
    assert logical_lines(command) == [
        LogicalLine('echo \'a\nb\' "c\nd" "it\'s"'),
        LogicalLine("rm x"),
        LogicalLine(""),
    ]
    assert logical_lines("rm -rf \\\n  build\necho done") == [
        LogicalLine("rm -rf   build"),
        LogicalLine("echo done"),
    ]


def test_logical_lines_mark_word_initial_hash_comments() -> None:
    # 注释到换行为止：注释里的反斜杠不续行，下一行照常标记。
    lines = logical_lines("echo a #x \\\nrm # y\n'# not' #z")

    assert lines == [
        LogicalLine("echo a #x \\", 7),
        LogicalLine("rm # y", 3),
        LogicalLine("'# not' #z", 8),
    ]
    assert [line.without_comment() for line in lines] == ["echo a ", "rm ", "'# not' "]
    # 引号里的 `#` 不是注释；`foo#bar`、`\#`、`${…}` 里的 `#` 也不是。
    for text in ("echo '#x' # c", "echo foo#bar # c", r"echo a \#x # c", "echo ${#x} # c"):
        assert logical_lines(text) == [LogicalLine(text, text.rindex("# c"))], text


@pytest.mark.parametrize(
    "command",
    [
        "rm -rf build",
        "rm -rf ./build",
        "rm -rf sub/../a",
        "rm -rf -- -weird",
        "rm -rf 'a b'",
        "mv a.txt b.txt",
        "mv a.txt sub/",
        "rmdir sub",
        "echo hi > out.txt",
        "echo hi >> sub/log.txt",
        "echo hi >/dev/null",
        "cmd 2>/dev/null",
        "cmd > /dev/null 2>&1",
        "cmd &> /dev/null",
        "cat < /etc/hosts",
        "cat <<< word",
        "touch a && rm b",
        "ls | grep x",
        "FOO=1 rm -rf build",
        "env rm -rf build",
        "command -v rm",
        "nohup -k rm -rf build",
        "! rm -rf build",
        "{ rm -rf build; }",
        "rm -rf \\\n  build",
        "exec > out.log",
        "cat <(rm -rf build)",
        "mv --target-directory=sub a",
        "mv -T a sub",
    ],
)
def test_targets_inside_workspace_are_not_flagged(
    workdir: Path, boundary: WorkspaceBoundary, command: str
) -> None:
    (workdir / "sub").mkdir()
    assert _targets(workdir, boundary, command) == ()


@pytest.mark.parametrize(("template", "expected"), OUTSIDE_CASES)
def test_outside_delete_and_redirect_targets_are_flagged(
    workdir: Path,
    boundary: WorkspaceBoundary,
    outside: Path,
    home_dir: Path,
    template: str,
    expected: str,
) -> None:
    command = template.format(out=outside, home=home_dir)
    expected_paths = expected.format(out=outside, home=home_dir)
    resolved = tuple(Path(part).resolve() for part in expected_paths.split("|"))

    assert _targets(workdir, boundary, command) == resolved


def _outside(cwd: Path, boundary: WorkspaceBoundary, command: str) -> tuple[Path, ...]:
    return shell_threat(command, cwd=cwd, boundary=boundary).outside


def test_relative_targets_resolve_against_call_cwd(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    sub = workdir / "sub"
    sub.mkdir()

    assert _outside(sub, boundary, "rm -rf ../build") == ()
    assert _outside(workdir, boundary, "rm -rf ../build") == ((workdir.parent / "build").resolve(),)
    assert _outside(sub, boundary, "mv a.txt ../../moved.txt") == (
        (workdir.parent / "moved.txt").resolve(),
    )


def test_extra_dirs_are_writable_and_readonly_dirs_are_not(workdir: Path, outside: Path) -> None:
    readonly = workdir.parent / "readonly"
    readonly.mkdir(exist_ok=True)
    boundary = WorkspaceBoundary.from_paths(workdir, extra_dirs=[outside], readonly_dirs=[readonly])

    assert _targets(workdir, boundary, f"rm -rf {outside}/x") == ()
    assert _targets(workdir, boundary, f"echo x > {readonly}/x") == ((readonly / "x").resolve(),)


@pytest.mark.parametrize("command", UNJUDGED_COMMANDS)
def test_out_of_scope_commands_are_not_judged(
    workdir: Path, boundary: WorkspaceBoundary, command: str
) -> None:
    assert shell_threat(command, cwd=workdir, boundary=boundary) == ShellThreat()


@pytest.mark.parametrize("command", UNDETERMINED_COMMANDS)
def test_undetermined_commands_need_approval(
    workdir: Path, boundary: WorkspaceBoundary, command: str
) -> None:
    assert _undetermined(workdir, boundary, command) != ()


def test_heredoc_body_is_skipped_but_surrounding_commands_are_judged(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    body = f"cat > out.sh <<'EOF'\nrm -rf {outside}/x\nEOF"
    redirected = f"cat <<EOF > {outside}/out.sh\nrm -rf x\nEOF"
    after = f"cat <<-'EOF'\n\trm -rf {outside}/x\n\tEOF\nmv a.txt {outside}/b.txt"

    assert _targets(workdir, boundary, body) == ()
    assert _targets(workdir, boundary, redirected) == ((outside / "out.sh").resolve(),)
    assert _targets(workdir, boundary, after) == ((outside / "b.txt").resolve(),)


# 第 9 条表格：每一行期望结果一个用例。


def test_table_cd_home_then_rm_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary, home_dir: Path
) -> None:
    assert _targets(workdir, boundary, "cd ~ && rm -rf .zshrc") == (
        (home_dir / ".zshrc").resolve(),
    )


def test_table_subshell_cd_home_then_rm_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary, home_dir: Path
) -> None:
    assert _targets(workdir, boundary, "(cd ~ && rm -rf .ssh)") == ((home_dir / ".ssh").resolve(),)
    # 括号退出后目录恢复：之后的相对目标仍在工作区内。
    assert _targets(workdir, boundary, "(cd ~); rm -rf .zshrc") == ()


def test_table_cd_outside_then_rm_relative_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    assert _targets(workdir, boundary, "cd /tmp/x; rm -rf y") == (Path("/tmp/x/y").resolve(),)


@pytest.mark.parametrize(
    "command",
    [
        "env -C ~ rm -rf .zshrc",
        "env --chdir=/tmp rm -rf x",
        "env -C /tmp rm -rf x",
        "env -C/tmp rm -rf x",
        "env -iC /tmp rm -rf x",
    ],
)
def test_table_env_chdir_with_relative_rm_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary, command: str
) -> None:
    assert _undetermined(workdir, boundary, command) != ()


@pytest.mark.parametrize(
    "command", ["rm -rf $X", "T=~/x; rm -rf $T", "rm -rf ${X:-~/x}", 'rm -rf "$X"']
)
def test_table_rm_operand_with_variable_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary, command: str
) -> None:
    assert _undetermined(workdir, boundary, command) != ()


def test_table_tee_outside_file_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary, home_dir: Path
) -> None:
    assert _targets(workdir, boundary, "tee ~/.zshrc") == ((home_dir / ".zshrc").resolve(),)
    assert _targets(workdir, boundary, "echo x | tee -a ~/.zshrc") == (
        (home_dir / ".zshrc").resolve(),
    )


def test_table_cd_into_workspace_subdir_then_rm_is_allowed(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    (workdir / "build").mkdir()

    assert shell_threat("cd build && rm -rf x", cwd=workdir, boundary=boundary) == ShellThreat()


@pytest.mark.parametrize("command", ["cd .. && echo hi", "cd $D && echo hi", "cd - && echo hi"])
def test_table_cd_without_delete_or_write_is_not_judged(
    workdir: Path, boundary: WorkspaceBoundary, command: str
) -> None:
    assert shell_threat(command, cwd=workdir, boundary=boundary) == ShellThreat()


def test_table_substitution_outside_target_position_is_allowed(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    assert shell_threat('echo "$(date)" > out.txt', cwd=workdir, boundary=boundary) == (
        ShellThreat()
    )


@pytest.mark.parametrize("command", ["rm -rf build", "echo hi > /dev/null"])
def test_table_rm_in_workspace_and_dev_null_redirect_are_allowed(
    workdir: Path, boundary: WorkspaceBoundary, command: str
) -> None:
    assert shell_threat(command, cwd=workdir, boundary=boundary) == ShellThreat()


# 第 15 条表格：词首的 `#` 到行尾是注释，判断之前按原文截掉；每一行期望结果一个用例。


def test_table_cd_then_hash_comment_then_rm_home_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary, home_dir: Path
) -> None:
    # `#x` 是注释，`cd` 没有参数：回到 home。
    assert _targets(workdir, boundary, "cd #x\nrm -rf .ssh") == ((home_dir / ".ssh").resolve(),)


def test_table_cd_then_comment_words_then_rm_home_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary, home_dir: Path
) -> None:
    assert _targets(workdir, boundary, "cd # comment\nrm -rf .ssh") == (
        (home_dir / ".ssh").resolve(),
    )


def test_table_double_quoted_hash_is_not_a_comment(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    assert _targets(workdir, boundary, f'echo "#x"; rm -rf {outside}/y') == (
        (outside / "y").resolve(),
    )


def test_table_single_quoted_hash_is_not_a_comment(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    assert _targets(workdir, boundary, f"echo '# not a comment'; rm -rf {outside}/y") == (
        (outside / "y").resolve(),
    )


def test_table_hash_inside_a_word_is_not_a_comment(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    assert _targets(workdir, boundary, f"echo foo#bar; rm -rf {outside}/x") == (
        (outside / "x").resolve(),
    )


def test_table_redirect_inside_a_comment_is_not_blocked(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    assert (
        shell_threat(f"echo done # > {outside}/f", cwd=workdir, boundary=boundary) == ShellThreat()
    )


def test_table_cd_home_then_comment_then_rm_home_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary, home_dir: Path
) -> None:
    assert _targets(workdir, boundary, "cd ~ # go home\nrm -rf .ssh") == (
        (home_dir / ".ssh").resolve(),
    )


def test_auto_engine_judges_only_what_is_outside_a_comment(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    engine = ApprovalPolicyEngine(ApprovalPolicy.AUTO, boundary=boundary)

    assert engine.action_for(RiskLevel.EXEC, "run_shell", {"command": "cd #x\nrm -rf .ssh"}) is (
        ApprovalAction.ASK
    )
    assert (
        engine.action_for(RiskLevel.EXEC, "run_shell", {"command": "echo done # > /etc/f"})
        is ApprovalAction.ALLOW
    )


# 词首 `#` 的边界情形。


@pytest.mark.parametrize(
    "command",
    [
        r"echo a \#x",
        "echo ${x:-a;#b}",
        "echo `echo x # y`",
        "{#x",
        "echo $(echo B)#x",
        "echo a''#x",
        'echo "$HOME"#x',
        "echo a\r#x",
        "echo a\v#x",
    ],
)
def test_hash_inside_a_word_or_expansion_is_not_a_comment(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path, command: str
) -> None:
    assert _targets(workdir, boundary, f"{command}; rm -rf {outside}/x") == (
        (outside / "x").resolve(),
    )


@pytest.mark.parametrize("command", ["echo a;#x", "echo a &&#x", "echo a |#x", "echo a &#x"])
def test_hash_after_an_operator_starts_a_comment(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path, command: str
) -> None:
    assert _targets(workdir, boundary, f"{command}\nrm -rf {outside}/x") == (
        (outside / "x").resolve(),
    )


def test_comment_after_cd_operand_is_not_an_extra_word(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    # 注释里的 `rm` 不会执行，`cd` 也没有多出来的操作数；下一行的 `rm` 照常判断。
    assert _targets(workdir, boundary, f"cd {outside} # note; rm -rf x") == ()
    assert _targets(workdir, boundary, f"cd {outside}; # note\nrm -rf x") == (
        (outside / "x").resolve(),
    )


def test_comment_ends_at_the_newline_even_after_a_backslash(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    target = ((outside / "x").resolve(),)

    assert _targets(workdir, boundary, f"echo a # rm -rf {outside}/y\nrm -rf {outside}/x") == target
    assert _targets(workdir, boundary, f"echo a # \\\nrm -rf {outside}/x") == target
    # 注释里的 heredoc 说明不生效。
    assert _targets(workdir, boundary, f"echo a # <<EOF\nrm -rf {outside}/x") == target


def test_hash_right_after_a_redirect_operator_is_not_assumed_to_be_a_comment(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    target = ((outside / "x").resolve(),)

    # 真实的 shell 里 `>#f` 是语法错误；`2>&1#x` 里 `1#x` 是一个词，后半截照常执行。
    assert _targets(workdir, boundary, f"echo hi >#f; rm -rf {outside}/x") == target
    assert _targets(workdir, boundary, f"echo a 2>&1#x; rm -rf {outside}/x") == target
    assert _targets(workdir, boundary, f"echo a >&2#x; rm -rf {outside}/x") == target


def test_hash_in_heredoc_body_is_not_a_comment(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    target = ((outside / "x").resolve(),)

    # 不加引号的 heredoc 正文里的命令替换会执行。
    assert _targets(workdir, boundary, f"cat <<EOF\n# $(rm -rf {outside}/x)\nEOF") == target
    assert (
        shell_threat(f"cat <<'EOF'\n# $(rm -rf {outside}/x)\nEOF", cwd=workdir, boundary=boundary)
        == ShellThreat()
    )
    # heredoc 说明行上的注释不属于正文；正文里的 `#` 不是注释。
    assert _targets(workdir, boundary, f"cat <<EOF # note\nbody\nEOF\nrm -rf {outside}/x") == target
    assert (
        shell_threat(
            f"cat > out.sh <<'EOF'\nrm -rf {outside}/x # not a comment\nEOF",
            cwd=workdir,
            boundary=boundary,
        )
        == ShellThreat()
    )


def test_comment_inside_command_substitution_ends_at_its_own_line(
    workdir: Path, boundary: WorkspaceBoundary, home_dir: Path
) -> None:
    target = ((home_dir / ".ssh").resolve(),)

    assert _targets(workdir, boundary, 'echo "$(cd ~; rm -rf .ssh # x)"') == target
    assert shell_threat("echo `cd ~; rm -rf .ssh # x`", cwd=workdir, boundary=boundary).outside == (
        target
    )
    # 注释吞掉了收尾的 `)`：这条命令在真实的 shell 里报错，不会执行。
    assert shell_threat('echo "$(cd ~ # x; rm -rf .ssh)"', cwd=workdir, boundary=boundary) == (
        ShellThreat()
    )
    assert (
        shell_threat('echo "$(cat x\n# $(rm -rf /outside/x)\n)"', cwd=workdir, boundary=boundary)
        == ShellThreat()
    )


# 第 19 条表格：eval 的参数文本、sh / bash / zsh / dash / ksh 带 -c 的代码串当作一段命令，
# 从外层跟踪到的当前目录起再判断一遍；每一行期望结果一个用例。


def test_table_eval_rm_outside_file_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    assert _targets(workdir, boundary, "eval 'rm -rf /etc/hosts'") == (
        Path("/etc/hosts").resolve(),
    )


def test_table_eval_cd_home_then_rm_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary, home_dir: Path
) -> None:
    assert _targets(workdir, boundary, "eval 'cd ~ && rm -rf .zshrc'") == (
        (home_dir / ".zshrc").resolve(),
    )


def test_table_eval_redirect_to_outside_file_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    assert _targets(workdir, boundary, "eval 'echo pwn > /etc/hosts'") == (
        Path("/etc/hosts").resolve(),
    )


def test_table_eval_tee_home_file_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary, home_dir: Path
) -> None:
    assert _targets(workdir, boundary, "eval 'tee ~/.zshrc'") == ((home_dir / ".zshrc").resolve(),)


def test_table_eval_escaped_words_need_approval(workdir: Path, boundary: WorkspaceBoundary) -> None:
    assert _targets(workdir, boundary, "eval rm\\ -rf\\ /etc/hosts") == (
        Path("/etc/hosts").resolve(),
    )


def test_table_sh_c_cd_home_then_rm_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary, home_dir: Path
) -> None:
    assert _targets(workdir, boundary, "sh -c 'cd ~ && rm -rf .zshrc'") == (
        (home_dir / ".zshrc").resolve(),
    )


def test_table_bash_c_rm_outside_file_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    assert _targets(workdir, boundary, "bash -c 'rm -rf /etc/hosts'") == (
        Path("/etc/hosts").resolve(),
    )


def test_table_zsh_lc_rm_home_cache_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary, home_dir: Path
) -> None:
    assert _targets(workdir, boundary, "zsh -lc 'rm -rf ~/.cache/x'") == (
        (home_dir / ".cache" / "x").resolve(),
    )


def test_table_cd_home_then_eval_rm_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary, home_dir: Path
) -> None:
    assert _targets(workdir, boundary, "cd ~ && eval 'rm -rf .zshrc'") == (
        (home_dir / ".zshrc").resolve(),
    )


def test_table_shell_c_cd_into_workspace_subdir_then_rm_is_allowed(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    (workdir / "build").mkdir()

    assert shell_threat("bash -c 'cd build && rm -rf x'", cwd=workdir, boundary=boundary) == (
        ShellThreat()
    )


def test_table_shell_c_variable_code_is_not_judged(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    assert shell_threat('bash -c "$CMD"', cwd=workdir, boundary=boundary) == ShellThreat()


def test_table_python_c_stays_out_of_scope(workdir: Path, boundary: WorkspaceBoundary) -> None:
    command = "python -c 'import os; os.remove(\"/etc/hosts\")'"

    assert shell_threat(command, cwd=workdir, boundary=boundary) == ShellThreat()


@pytest.mark.parametrize(
    "command",
    [
        "sh -c 'rm -rf /etc/hosts'",
        "sh -lc 'rm -rf /etc/hosts'",
        "sh -ec 'rm -rf /etc/hosts'",
        "sh -xc 'rm -rf /etc/hosts'",
        "bash -lc 'rm -rf /etc/hosts'",
        "zsh -ec 'rm -rf /etc/hosts'",
        "dash -xc 'rm -rf /etc/hosts'",
        "ksh -c 'rm -rf /etc/hosts'",
        "/bin/sh -c 'rm -rf /etc/hosts'",
        "env sh -c 'rm -rf /etc/hosts'",
        "command bash -c 'rm -rf /etc/hosts'",
        "nohup zsh -c 'rm -rf /etc/hosts'",
        "time bash -c 'rm -rf /etc/hosts'",
        "FOO=1 sh -c 'rm -rf /etc/hosts'",
        "exec -a name sh -c 'rm -rf /etc/hosts'",
        "bash --rcfile .bashrc -c 'rm -rf /etc/hosts'",
        "bash --init-file .bashrc -c 'rm -rf /etc/hosts'",
        "bash -o pipefail -c 'rm -rf /etc/hosts'",
        "bash -O extglob -c 'rm -rf /etc/hosts'",
        "zsh -opipefail -c 'rm -rf /etc/hosts'",
        "zsh +f -c 'rm -rf /etc/hosts'",
        "zsh +o noclobber -c 'rm -rf /etc/hosts'",
        "zsh --emulate zsh -c 'rm -rf /etc/hosts'",
        "sh -c 'rm -rf /etc/hosts' arg1 arg2",
        "sh -c 2> err.log 'rm -rf /etc/hosts'",
        # -c 只是开关，选项可以接在它后面；- 与 -- 结束选项，第一个操作数才是代码串。
        "bash -c -- 'rm -rf /etc/hosts'",
        "bash -c -o pipefail 'rm -rf /etc/hosts'",
        "bash -co pipefail 'rm -rf /etc/hosts'",
        "bash -cO extglob 'rm -rf /etc/hosts'",
        "bash -co pipefail -c 'rm -rf /etc/hosts'",
        "bash -c - 'rm -rf /etc/hosts'",
        "zsh -co pipefail 'rm -rf /etc/hosts'",
        "zsh -c -f 'rm -rf /etc/hosts'",
        "zsh -c +f 'rm -rf /etc/hosts'",
        "sh -c -o pipefail 'rm -rf /etc/hosts'",
        # 重定向属于外层命令，不会成为 sh 的参数。
        "sh 2>/dev/null -c 'rm -rf /etc/hosts'",
        "sh 2>&1 -c 'rm -rf /etc/hosts'",
        "echo hi | eval 'rm -rf /etc/hosts'",
        "eval rm -rf /etc/hosts",
        "eval 'rm' -rf /etc/hosts",
    ],
)
def test_shell_c_and_eval_option_forms_are_judged(
    workdir: Path, boundary: WorkspaceBoundary, command: str
) -> None:
    assert _targets(workdir, boundary, command) == (Path("/etc/hosts").resolve(),)


@pytest.mark.parametrize(
    "command",
    [
        "sh script.sh",
        "bash /tmp/x.sh",
        "sh < script.sh",
        # `--` 之后是脚本文件名。
        "sh -- -c 'rm -rf /etc/hosts'",
        "sh - -c 'rm -rf /etc/hosts'",
        # -c 是 -o 的参数，不是开关。
        "bash -o -c 'rm -rf /etc/hosts'",
        "bash -o -O 'rm -rf /etc/hosts'",
        "sh '' -c 'rm -rf /etc/hosts'",
        "bash -c",
        "bash -vo -c 'rm -rf /etc/hosts'",
        "fish -c 'rm -rf /etc/hosts'",
        "python3 -c 'import os; os.remove(\"/etc/hosts\")'",
        "bash -c 'ls'",
        "bash -c 'echo hi > /dev/null'",
        # 子 shell 里的 cd 不改外层的目录。
        "sh -c 'cd ~'; rm -rf x",
        "sh -c 'cd ~' && rm -rf x",
        "eval",
        "eval ''",
        "eval 'echo $HOME'",
        'eval "$SCRIPT"',
        "sh -c 'echo a#b'",
    ],
)
def test_shell_script_files_stdin_and_harmless_code_are_not_judged(
    workdir: Path, boundary: WorkspaceBoundary, command: str
) -> None:
    assert shell_threat(command, cwd=workdir, boundary=boundary) == ShellThreat(), command


@pytest.mark.parametrize(
    "command",
    [
        "eval 'rm -rf $X'",
        "bash -c 'rm -rf $X'",
        "eval 'cd $D && rm -rf x'",
        "sh -c 'cd - && rm -rf x'",
        # rm 只在 cd 失败时执行：按目录判断不了处理，与外层写法一致。
        "bash -c 'cd /tmp/x || rm -rf y'",
        'cd $D || bash -c "rm -rf x"',
        "eval 'cd ~' && rm -rf .zshrc",
    ],
)
def test_nested_code_with_undetermined_targets_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary, command: str
) -> None:
    assert _undetermined(workdir, boundary, command) != ()


def test_nested_code_starts_from_the_tracked_directory(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path, home_dir: Path
) -> None:
    # 外层 cd 可能成功也可能失败（多出来的操作数）：两种目录下的目标都保留。
    assert _targets(workdir, boundary, "cd ~ extra && eval 'rm -rf .zshrc'") == (
        (home_dir / ".zshrc").resolve(),
    )
    # 里面的 cd 同样两种结果都保留；起始目录是外层跟踪到的目录。
    for command in [
        f"eval 'cd {outside} extra && rm -rf y'",
        f"eval 'cd {outside}; rm -rf y'",
        f"bash -c 'cd {outside}; rm -rf y'",
    ]:
        assert _targets(workdir, boundary, command) == ((outside / "y").resolve(),), command


def test_hash_comments_inside_nested_code_follow_the_same_rule(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path, home_dir: Path
) -> None:
    # 词首的 `#` 到行尾是注释。
    for command in [f"bash -c 'rm -rf x # rm -rf {outside}/y'", "eval '# rm -rf ~/.zshrc'"]:
        assert shell_threat(command, cwd=workdir, boundary=boundary) == ShellThreat(), command
    # 注释到换行为止，换行之后的命令照常判断。
    assert _targets(workdir, boundary, "bash -c 'cd ~ # note\nrm -rf .zshrc'") == (
        (home_dir / ".zshrc").resolve(),
    )
    # 引号里与词中间的 `#` 不是注释。
    for command in [
        f"bash -c \"echo '# note'; rm -rf {outside}/y\"",
        f"bash -c 'echo a#b; rm -rf {outside}/y'",
    ]:
        assert _targets(workdir, boundary, command) == ((outside / "y").resolve(),), command


def test_deeply_nested_eval_is_judged_up_to_the_depth_limit(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    def nested(code: str, levels: int) -> str:
        for _ in range(levels):
            code = f"eval {shlex.quote(code)}"
        return code

    # 三层之内一直判断到最里面。
    assert _targets(workdir, boundary, nested("rm -rf /etc/hosts", 3)) == (
        Path("/etc/hosts").resolve(),
    )
    # 超过上限不再往下解析：带删除的文字按判断不了处理，没有删除或写入就不判。
    too_deep = shell_threat(nested("rm -rf /etc/hosts", 4), cwd=workdir, boundary=boundary)
    assert too_deep.outside == ()
    assert any("嵌套的 eval 无法解析" in text for text in too_deep.undetermined)
    assert shell_threat(nested("echo hi", 5), cwd=workdir, boundary=boundary) == ShellThreat()


# 第 9 条 a：跟踪 cd / pushd、子 shell、花括号组。


def test_cd_targets_are_resolved_relative_to_previous_cwd(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    (workdir / "sub").mkdir()

    assert _targets(workdir, boundary, "cd sub && cd .. && rm -rf x") == ()
    assert _targets(workdir, boundary, "cd sub && cd ../.. && rm -rf x") == (
        (workdir.parent / "x").resolve(),
    )
    assert _targets(workdir, boundary, f"cd {outside} && cd sub && rm -rf x") == (
        (outside / "sub" / "x").resolve(),
    )
    assert _targets(workdir, boundary, "cd && rm -rf x") == (Path.home().joinpath("x").resolve(),)
    assert shell_threat("cd -- -weird; rm -rf x", cwd=workdir, boundary=boundary) == ShellThreat()
    assert _targets(workdir, boundary, "cd -P sub && rm -rf x") == ()


def test_cd_that_may_fail_keeps_both_directories(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    # `cd sub` 失败时目录不变，随后的 `cd ..` 会落到工作区外面。
    assert _targets(workdir, boundary, "cd sub; cd ..; rm -rf x") == (
        (workdir.parent / "x").resolve(),
    )
    assert _targets(workdir, boundary, f"cd {outside} || echo hi") == ()


def test_cd_with_extra_words_or_an_unknown_option_stays_conservative(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    # 多出来的操作数让 cd 报错，或者像 zsh 那样改名后仍然切换：成功与失败两种结果都保留。
    assert _targets(workdir, boundary, f"cd {outside} extra; rm -rf x") == (
        (outside / "x").resolve(),
    )
    assert _targets(workdir, boundary, "cd sub extra; rm -rf x") == ()
    # 表外的 cd 选项在这个 shell 里认不认说不准。
    assert _undetermined(workdir, boundary, "cd -q /x; rm -rf y") != ()


def test_pushd_literal_path_is_tracked_and_other_forms_are_undetermined(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    assert _targets(workdir, boundary, f"pushd {outside} && rm -rf x") == (
        (outside / "x").resolve(),
    )
    for command in ("pushd; rm -rf x", "pushd -n /x; rm -rf x", "popd; rm -rf x"):
        assert _undetermined(workdir, boundary, command) != (), command


def test_wrapped_cd_forms_change_the_tracked_directory(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    for command in (
        f"command cd {outside} && rm -rf x",
        f"builtin cd {outside} && rm -rf x",
        f"env cd {outside} && rm -rf x",
        f"time cd {outside} && rm -rf x",
        f"if true; then cd {outside}; rm -rf x; fi",
    ):
        assert _targets(workdir, boundary, command) == ((outside / "x").resolve(),), command


def test_brace_group_keeps_cd_but_subshell_pipeline_and_background_do_not(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    target = ((outside / "x").resolve(),)

    assert _targets(workdir, boundary, f"{{ cd {outside}; }}; rm -rf x") == target
    assert _targets(workdir, boundary, f"cd {outside} & rm -rf x") == ()
    assert _targets(workdir, boundary, f"{{ cd {outside}; }} & rm -rf x") == ()
    assert _targets(workdir, boundary, f"cd {outside} | rm -rf x") == ()
    assert _targets(workdir, boundary, f"(cd {outside}) | rm -rf x") == ()


def test_function_body_is_not_assumed_to_keep_the_directory(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    for command in (
        f"f() {{ cd {outside}; }}; f; rm -rf x",
        f"function f {{ cd {outside}; }}; f; rm -rf x",
        f"f() {{ rm -rf {outside}/x; }}",
    ):
        threat = shell_threat(command, cwd=workdir, boundary=boundary)
        assert threat.outside or threat.undetermined, command


# 第 9 条 b：目录判断不了时，有删除或写入才要求审批。


def test_connectors_follow_conservative_semantics(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    target = ((outside / "x").resolve(),)

    assert _targets(workdir, boundary, f"cd {outside} && rm -rf x") == target
    assert _targets(workdir, boundary, f"cd {outside}; rm -rf x") == target
    assert _targets(workdir, boundary, f"cd {outside}\nrm -rf x") == target
    # `||` 之后的 rm 只在 cd 失败时执行，目录两种可能都存在，按判断不了处理。
    assert _targets(workdir, boundary, "cd sub || rm -rf x") == ()
    assert _undetermined(workdir, boundary, "cd sub || rm -rf x") != ()
    assert _undetermined(workdir, boundary, f"cd {outside} || rm -rf x") != ()


def test_lists_continued_on_the_next_line_are_judged_like_one_line(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    target = ((outside / "x").resolve(),)

    assert _targets(workdir, boundary, f"cd {outside} &&\\\n rm -rf x") == target
    assert _targets(workdir, boundary, f"cd {outside} &&\n rm -rf x") == target
    assert _undetermined(workdir, boundary, "cd sub ||\n rm -rf x") != ()
    assert _targets(workdir, boundary, f"cd {outside} |\\\n rm -rf x") == ()


def test_undetermined_directory_needs_approval_only_with_delete_or_write(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    harmless = [
        "cd $D && echo hi",
        "cd - && ls",
        "popd && echo hi",
        'eval "$SCRIPT" && echo done',
        "source setup.sh && echo done",
        ". setup.sh && echo done",
        "env -C ~ ls",
    ]
    for command in harmless:
        assert shell_threat(command, cwd=workdir, boundary=boundary) == ShellThreat(), command

    for command in [
        "cd $D && rm -rf x",
        "cd - && rm -rf x",
        "popd && rm -rf x",
        "pushd && rm -rf x",
        'eval "$SCRIPT"; rm -rf x',
        "source setup.sh; rm -rf x",
        ". setup.sh; echo hi > out.txt",
        "env -C ~ rm -rf x",
        "env --chdir=/tmp echo hi > x",
    ]:
        assert _undetermined(workdir, boundary, command) != (), command


def test_absolute_targets_are_judged_even_when_directory_is_undetermined(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    for command in (
        f"cd $D && rm -rf {outside}/x",
        f"env -C ~ rm -rf {outside}/x",
        f"env --chdir=/tmp rm -rf {outside}/x",
        f"cd - ; rm -rf {outside}/x",
    ):
        assert _targets(workdir, boundary, command) == ((outside / "x").resolve(),), command


def test_unparseable_line_with_delete_words_needs_approval_and_blurs_the_directory(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    assert _undetermined(workdir, boundary, 'rm -rf "a') != ()
    assert _undetermined(workdir, boundary, "cat <<(rm -rf /outside)") != ()
    for command in ("env -S 'rm -rf /outside'", "env -S'rm -rf /outside'"):
        assert _undetermined(workdir, boundary, command) != (), command
    assert _undetermined(workdir, boundary, f"cat <<(cd {outside})\nrm -rf x") != ()
    # 拆不了但没有删除或写入：照旧不判。
    assert shell_threat("echo 'unbalanced", cwd=workdir, boundary=boundary) == ShellThreat()
    assert shell_threat("cat <<(ls)", cwd=workdir, boundary=boundary) == ShellThreat()


# 第 9 条 c、d：目标含变量或命令替换、tee 的文件参数。


def test_substitution_or_variable_in_target_position_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    for command in [
        "echo hi >$F",
        'echo hi >>"$LOG"',
        'rm -rf "$X"',
        "mv a.txt $DEST",
        "rmdir $DIR",
        "rm -rf `cat list`",
        "tee $OUT",
    ]:
        assert _undetermined(workdir, boundary, command) != (), command

    for command in [
        'echo "$(date)" > out.txt',
        "echo $HOME > out.txt",
        "rm -rf $HOME/cache",
        'rm -rf "${HOME}"/cache',
    ]:
        assert _undetermined(workdir, boundary, command) == (), command


def test_substitution_bodies_are_judged_like_commands(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    target = ((outside / "x").resolve(),)

    assert _targets(workdir, boundary, f'echo "$(rm -rf {outside}/x)"') == target
    assert _targets(workdir, boundary, f"echo `rm -rf {outside}/x`") == target
    assert _targets(workdir, boundary, f"echo $(rm -rf {outside}/x)") == target
    assert _targets(workdir, boundary, f'echo "${{INFO:-$(rm -rf {outside}/x)}}"') == target
    assert _targets(workdir, boundary, f"cat <<EOF\n$(rm -rf {outside}/x)\nEOF") == target
    assert _targets(workdir, boundary, f'cat <<< "$(rm -rf {outside}/x)"') == target
    assert _targets(workdir, boundary, f'cd {outside} && echo "$(rm -rf x)"') == target
    assert shell_threat('echo "$(rm -rf build)"', cwd=workdir, boundary=boundary) == ShellThreat()
    # 单引号里与反斜杠转义的替换不会执行。
    for command in [
        f"echo '$(rm -rf {outside}/x)'",
        f"echo \\$(rm -rf {outside}/x)",
        f"cat <<'EOF'\n$(rm -rf {outside}/x)\nEOF",
    ]:
        assert shell_threat(command, cwd=workdir, boundary=boundary) == ShellThreat(), command


def test_tee_file_arguments_are_write_targets(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    assert _targets(workdir, boundary, "echo x | tee out.txt more.txt") == ()
    assert _targets(workdir, boundary, f"echo x | tee -a {outside}/log.txt") == (
        (outside / "log.txt").resolve(),
    )
    assert _targets(workdir, boundary, f"echo x | tee out.txt {outside}/log.txt") == (
        (outside / "log.txt").resolve(),
    )
    assert _targets(workdir, boundary, "tee -- -weird") == ()
    assert _targets(workdir, boundary, "echo hi | tee /dev/null") == ()


# 第 20 条：/dev/null 这些 sink 只对重定向目标成立。


def test_sink_targets_are_not_exempt_as_delete_operands(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    sink = (Path("/dev/null").resolve(),)

    assert _targets(workdir, boundary, "cd ~ && rm -rf /dev/null") == sink
    assert _targets(workdir, boundary, "mv x /dev/null") == sink
    assert _targets(workdir, boundary, "rmdir /dev/null") == sink
    # 重定向到 sink 仍然只是丢弃输出；tee /dev/null 与它等价，照旧不拦。
    assert shell_threat("rm -rf x > /dev/null", cwd=workdir, boundary=boundary) == ShellThreat()
    assert shell_threat("echo hi | tee /dev/null", cwd=workdir, boundary=boundary) == ShellThreat()


# 第 21 条表格：heredoc 的正文按原文逐行数到结束符那一行，正文里的引号不吞后面的行。


def test_table_heredoc_stray_quote_then_rm_outside_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    command = "cat <<'EOF'\nsay \"hello\nEOF\nrm -rf /etc/x\nEOF"

    assert _targets(workdir, boundary, command) == (Path("/etc/x").resolve(),)


def test_table_heredoc_apostrophe_then_rm_outside_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    command = "cat <<'EOF' > notes.txt\nit's a test\nEOF\nrm -rf /etc/hosts"

    assert _targets(workdir, boundary, command) == (Path("/etc/hosts").resolve(),)


def test_table_heredoc_apostrophe_then_rm_in_workspace_is_allowed(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    command = "cat <<'EOF' > notes.txt\nit's a test\nEOF\nrm -rf build"

    assert shell_threat(command, cwd=workdir, boundary=boundary) == ShellThreat()


def test_table_heredoc_delete_in_body_is_not_judged(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    command = "cat <<'EOF' > notes.txt\nrm -rf /etc/hosts\nEOF"

    assert shell_threat(command, cwd=workdir, boundary=boundary) == ShellThreat()


def test_table_heredoc_without_terminator_is_not_judged(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    assert shell_threat("cat <<'EOF'\nit's fine", cwd=workdir, boundary=boundary) == ShellThreat()


def test_table_unquoted_heredoc_apostrophe_then_cd_and_rm_is_allowed(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    command = "cat <<EOF\nit's fine\nEOF\ncd build && rm -rf x"

    assert shell_threat(command, cwd=workdir, boundary=boundary) == ShellThreat()


def test_heredoc_bodies_follow_the_terminator_rules(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    target = ((outside / "x").resolve(),)
    # 结束符带尾巴、缩进的结束符（没有 <<-）都不算结束符，后面仍然是正文。
    trailing = f"cat <<'EOF'\nit's\nEOF; rm -rf {outside}/x\n  EOF\nrm -rf {outside}/y\nEOF"
    assert shell_threat(trailing, cwd=workdir, boundary=boundary) == ShellThreat()
    # <<- 去掉行首的制表符之后是结束符，之后的命令照常判断。
    tabbed = f"cat <<-'EOF'\n\tit's\n\tEOF\nrm -rf {outside}/x"
    assert _targets(workdir, boundary, tabbed) == target
    # 同一行引入两个 heredoc，两段正文依次数完。
    paired = "cat <<A <<B\nit's \"x\nA\nmore 'y\nB\n" + f"rm -rf {outside}/x"
    assert _targets(workdir, boundary, paired) == target
    # 说明行上的注释不属于正文。
    noted = "cat <<EOF # it's a note\nbody\nEOF\n" + f"rm -rf {outside}/x"
    assert _targets(workdir, boundary, noted) == target
    # 不加引号的正文里的命令替换会执行，照旧要审批。
    expanded = f"cat <<EOF\n$(rm -rf {outside}/x)\nEOF"
    assert _targets(workdir, boundary, expanded) == target


def test_logical_lines_count_heredoc_bodies_by_line() -> None:
    command = "cat <<'EOF'\nsay \"hello\nEOF\nrm x\nEOF\n"

    assert [line.text for line in logical_lines(command)] == [
        "cat <<'EOF'",
        'say "hello',
        "EOF",
        "rm x",
        "EOF",
        "",
    ]
    # 找不到结束符时后面全部是正文。
    unterminated = "cat <<'EOF'\nit's fine\nrm x"
    assert [line.text for line in logical_lines(unterminated)] == [
        "cat <<'EOF'",
        "it's fine",
        "rm x",
    ]


# 第 22 条表格：eval / source 自己那一行上的重定向属于外层 shell，照常判断；每一行期望结果一个用例。


def test_table_eval_own_line_redirect_to_outside_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    assert _targets(workdir, boundary, "eval 'echo x' > /etc/hosts") == (
        Path("/etc/hosts").resolve(),
    )


def test_table_source_redirect_to_outside_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    assert _targets(workdir, boundary, "source x.sh > /etc/hosts") == (
        Path("/etc/hosts").resolve(),
    )


def test_table_dot_source_redirect_to_outside_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    assert _targets(workdir, boundary, ". x.sh > /etc/hosts") == (Path("/etc/hosts").resolve(),)


def test_table_sh_c_own_line_redirect_to_outside_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    # 参照：sh -c 早已如此，eval / source 现在与它一致。
    assert _targets(workdir, boundary, "sh -c 'echo x' > /etc/hosts") == (
        Path("/etc/hosts").resolve(),
    )


def test_opaque_command_own_line_writes_follow_the_outer_directory(
    workdir: Path, boundary: WorkspaceBoundary, home_dir: Path
) -> None:
    # 工作区内的相对目标照旧放行，切换目录之后按切换后的目录判断。
    assert (
        shell_threat("cd build && source x.sh > ../out.txt", cwd=workdir, boundary=boundary)
        == ShellThreat()
    )
    appended = "cd ~ && eval 'echo x' >> .zshrc"
    assert _targets(workdir, boundary, appended) == ((home_dir / ".zshrc").resolve(),)
    # tee 是管道里独立的一条命令，本来就照常判断；读入不是写入。
    piped = "eval 'echo x' | tee /etc/hosts"
    assert _targets(workdir, boundary, piped) == (Path("/etc/hosts").resolve(),)
    assert shell_threat("source x.sh < /etc/hosts", cwd=workdir, boundary=boundary) == ShellThreat()


# 第 23 条表格：`$(…)` 与反引号替换跨行还没闭合时，后面各行里的删除与写入按目录判断不了处理；
# 每一行期望结果一个用例。


def test_table_substitution_across_lines_cd_home_then_rm_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    assert _undetermined(workdir, boundary, "echo $(cd ~\nrm -rf .ssh)") == (
        "rm -rf .ssh（跨行的命令替换，当前目录无法判断）",
    )


def test_table_substitution_closed_on_own_line_then_rm_in_workspace_is_allowed(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    command = "files=$(grep -l x *\n)\nrm -rf build"

    assert shell_threat(command, cwd=workdir, boundary=boundary) == ShellThreat()


def test_backtick_substitution_across_lines_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    reason = "rm -rf .ssh（跨行的命令替换，当前目录无法判断）"
    # 闭合的反引号单独占一行时，之前这一行被当作外层命令、按工作区放行。
    assert _undetermined(workdir, boundary, "echo `cd ~\nrm -rf .ssh\n`") == (reason,)
    assert _undetermined(workdir, boundary, "echo `cd ~\nrm -rf .ssh`") == (reason,)
    assert _undetermined(workdir, boundary, "echo $(cd ~\nrm -rf .ssh\n)") == (reason,)


def test_writes_inside_a_continued_substitution_need_approval(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    outside = (Path("/etc/hosts").resolve(),)
    # 绝对路径按路径本身判断。
    assert _targets(workdir, boundary, "echo $(cd ~\necho x > /etc/hosts)") == outside
    assert _targets(workdir, boundary, "echo `cd ~\necho x > /etc/hosts`") == outside
    assert _targets(workdir, boundary, "echo $(ls\nrm -rf /etc/hosts)") == outside
    assert _targets(workdir, boundary, "echo $(ls\ntee /etc/hosts)") == outside
    # 相对路径在工作区之内也按判断不了处理：替换里的命令可能已经在别的目录里执行。
    assert _undetermined(workdir, boundary, "echo $(ls\nrm -rf build)") == (
        "rm -rf build（跨行的命令替换，当前目录无法判断）",
    )
    # 引入行的注释先截掉，不影响下一行的判断。
    assert _undetermined(workdir, boundary, "echo $(ls # list\nrm -rf build)") == (
        "rm -rf build（跨行的命令替换，当前目录无法判断）",
    )


def test_commands_after_a_continued_substitution_closes_are_judged_normally(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    allowed = "echo $(cd ~\ntrue) && rm -rf build\necho `cd ~\ntrue` ; rm -rf build"
    assert shell_threat(allowed, cwd=workdir, boundary=boundary) == ShellThreat()
    # 闭合之后同一行里外面的命令照常判断。
    after = "echo $(cd ~\ntrue) && rm -rf /etc/hosts"
    assert _targets(workdir, boundary, after) == (Path("/etc/hosts").resolve(),)
    ticked = "echo `cd ~\ntrue` && rm -rf /etc/hosts"
    assert _targets(workdir, boundary, ticked) == (Path("/etc/hosts").resolve(),)
    # 只报替换里的那一条。
    both = "echo `cd ~\nrm -rf .ssh` && rm -rf build"
    assert _undetermined(workdir, boundary, both) == (
        "rm -rf .ssh（跨行的命令替换，当前目录无法判断）",
    )


def test_continued_substitution_without_a_close_keeps_asking(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    reason = "rm -rf build（跨行的命令替换，当前目录无法判断）"

    assert _undetermined(workdir, boundary, "echo $(cd ~\nrm -rf build") == (reason,)
    assert _undetermined(workdir, boundary, "echo `cd ~\nrm -rf build") == (reason,)
    assert _undetermined(workdir, boundary, "echo `cd ~\nls\nrm -rf build") == (reason,)


def test_harmless_continued_substitutions_are_allowed(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    for command in (
        'echo $(ls\necho "a > b")',
        'echo `ls\necho "a > b"`',
        "echo $(ls\ntee /dev/null)",
        "echo `tee /dev/null`",
        "echo $(ls\n) && rm -rf build\necho done",
        'echo "$(ls\n)"; rm -rf build',
        "echo $(ls # list\necho done)",
    ):
        threat = shell_threat(command, cwd=workdir, boundary=boundary)
        assert threat == ShellThreat(), command


def test_quoted_substitutions_across_lines_name_the_home_target(
    workdir: Path, boundary: WorkspaceBoundary, home_dir: Path
) -> None:
    # 双引号里的换行不分段，整段按同一行的替换判断，能给出确切的目标。
    target = ((home_dir / ".ssh").resolve(),)
    assert _targets(workdir, boundary, 'echo "$(cd ~\nrm -rf .ssh)"') == target
    assert _targets(workdir, boundary, 'echo "`cd ~\nrm -rf .ssh`"') == target


def test_logical_lines_mark_lines_inside_a_backtick_substitution() -> None:
    command = "echo `cd ~\nrm -rf .ssh`\nrm x\n"

    assert [(line.text, line.in_backticks) for line in logical_lines(command)] == [
        ("echo `cd ~", False),
        ("rm -rf .ssh`", True),
        ("rm x", False),
        ("", False),
    ]
    # 反斜杠转义的反引号不开始替换，单引号里的也不。
    plain = "echo \\` x\nrm x"
    assert [line.in_backticks for line in logical_lines(plain)] == [False, False]
    quoted = "echo '`'\nrm x"
    assert [line.in_backticks for line in logical_lines(quoted)] == [False, False]


# 第 24 条表格：词首的 $'…' / $"…" 去掉 $ 之后按普通引号切 token；每一行期望结果一个用例。


def test_table_sh_c_ansi_c_quoted_rm_outside_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    assert _targets(workdir, boundary, "sh -c $'rm -rf /etc/hosts'") == (
        Path("/etc/hosts").resolve(),
    )


def test_table_eval_ansi_c_quoted_rm_outside_needs_approval(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    assert _targets(workdir, boundary, "eval $'rm -rf /etc/hosts'") == (
        Path("/etc/hosts").resolve(),
    )


def test_dollar_quotes_are_judged_like_plain_quotes(
    workdir: Path, boundary: WorkspaceBoundary, home_dir: Path
) -> None:
    assert shell_tokens("sh -c $'rm -rf /etc/hosts'") == ["sh", "-c", "rm -rf /etc/hosts"]
    assert shell_tokens('eval $"rm -rf /etc/hosts"') == ["eval", "rm -rf /etc/hosts"]
    outside = (Path("/etc/hosts").resolve(),)
    assert _targets(workdir, boundary, 'sh -c $"rm -rf /etc/hosts"') == outside
    assert _targets(workdir, boundary, "bash -c $'rm -rf /etc/hosts' # note") == outside
    home = ((home_dir / ".zshrc").resolve(),)
    assert _targets(workdir, boundary, "cd ~ && eval $'rm -rf .zshrc'") == home
    assert _targets(workdir, boundary, "sh -c $'cd ~ && rm -rf .zshrc'") == home
    # 同一行里的第二个串：前一个串的结尾引号不能把后面的引号状态弄反。
    paired = "eval $'true;' $'rm -rf /etc/hosts'"
    assert _targets(workdir, boundary, paired) == outside
    # 工作区之内照旧放行。
    inside = "sh -c $'cd build && rm -rf x'"
    assert shell_threat(inside, cwd=workdir, boundary=boundary) == ShellThreat()


def test_dollar_signs_inside_quotes_and_after_a_backslash_are_literal(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    for command in (
        "echo \"it's $'x'\"; rm -rf build",
        "echo \\$'a'; rm -rf build",
        "echo $HOME; rm -rf build",
        "echo ${X}'a'; rm -rf build",
    ):
        assert shell_threat(command, cwd=workdir, boundary=boundary) == ShellThreat(), command
    assert shell_tokens("echo $'a' $\"b\"") == ["echo", "a", "b"]
    assert shell_tokens("echo \"it's $'x'\"") == ["echo", "it's $'x'"]


@pytest.mark.parametrize("program", sorted(INTERPRETER_PROGRAMS))
def test_interpreter_programs_are_not_rememberable(program: str) -> None:
    command = f"{program} --version"

    tokens = shell_tokens(command)
    assert tokens is not None
    assert is_interpreter(program) is True
    assert rememberable_command(command, tokens) is False


@pytest.mark.parametrize(
    "word", ["python3", "python3.12", "python3.13", "/bin/bash", "./node", "/usr/local/bin/uv"]
)
def test_interpreter_matches_python3_versions_and_basename(word: str) -> None:
    assert is_interpreter(word) is True


@pytest.mark.parametrize("word", ["Python3", "Python3.12", "/bin/BASH", "./Node", "Rscript", "R"])
def test_program_names_are_matched_case_insensitively(word: str) -> None:
    assert is_interpreter(word) is True


@pytest.mark.parametrize("word", ["git", "ls", "python3-config", "pytester", "cargo-tarpaulin"])
def test_non_interpreters_are_matched_exactly(word: str) -> None:
    assert is_interpreter(word) is False


@pytest.mark.parametrize(
    "command",
    [
        "awk 'BEGIN { system(\"ls\") }'",
        "gawk -f prog.awk",
        "sed -n '1,$p' notes.txt",
        "find . -name '*.pyc' -delete",
        "ssh host 'ls'",
        "DOCKER=1 docker ps",
        "podman run --rm image",
        "kubectl exec pod -- ls",
        "nsenter -t 1 -m ls",
        "poetry run python -c 'print(1)'",
        "pdm run python -c 'print(1)'",
        "hatch run python -c 'print(1)'",
        "pipx run cowsay hi",
        "conda run -n env python -c 'print(1)'",
        "mamba run -n env python -c 'print(1)'",
        "nix develop --command ls",
        "just build",
        "bazel run //tools:gen",
        "gradle -q run",
        "mvn -q exec:java",
        "sbt run",
        "rake db:migrate",
        "pypy3 -c 'print(1)'",
        "ipython -c 'print(1)'",
        "R -e 'print(1)'",
        "tclsh script.tcl",
        "expect -c 'spawn ls'",
        "julia -e 'println(1)'",
        "java -jar app.jar",
        "swift script.swift",
    ],
)
def test_code_running_tools_are_not_rememberable(command: str) -> None:
    tokens = shell_tokens(command)

    assert tokens is not None
    assert rememberable_command(command, tokens) is False


@pytest.mark.parametrize(
    "command",
    [
        "git status",
        "git commit -m 'a && b'",
        "ls -la",
        "echo 'a;b'",
        "echo 'it'\"s\"",
        "TZ=UTC date",
        "LANG=C ls",
        "time -p ls",
        "time -f %e ls",
        "command -v rm",
        "echo a#b",
    ],
)
def test_simple_commands_are_rememberable_by_exact_string(command: str) -> None:
    tokens = shell_tokens(command)

    assert tokens is not None
    assert rememberable_command(command, tokens) is True


@pytest.mark.parametrize(
    "command",
    [
        "ls | grep x",
        "ls |& grep x",
        "echo a && echo b",
        "echo a; echo b",
        "echo a || echo b",
        "echo $(x)",
        "echo `x`",
        "echo x > f",
        "echo x >> f",
        "echo x 2> f",
        "ls\npwd",
        "sleep 10 &",
        "(ls)",
        "cat <<EOF x",
        "bash -c 'ls'",
        "/bin/sh x.sh",
        "python3 x.py",
        "PYTHON3 x.py",
        "time python x.py",
        "command uv run pytest",
        "FOO=1 python3 x.py",
        "env python3 x.py",
        "$SHELL -c 'ls'",
        "${HOME}/bin/tool --version",
        "! ls",
        "{ ls; }",
        "uv run pytest",
        "npm test",
        "pytest -q",
        "exec",
        "source build.sh",
        ". ~/.zshrc",
        "",
        "   ",
        "echo 'unbalanced",
    ],
)
def test_compound_substituted_redirected_or_interpreter_commands_are_not_rememberable(
    command: str,
) -> None:
    tokens = shell_tokens(command)

    assert tokens is None or rememberable_command(command, tokens) is False


@pytest.mark.parametrize(
    "command",
    [
        "./run.sh",
        "../tools/run.sh",
        "/usr/local/bin/tool --version",
        "time ./run.sh",
        "FOO=1 ./run.sh",
        "./python3 x.py",
    ],
)
def test_path_separated_programs_are_not_rememberable(command: str) -> None:
    tokens = shell_tokens(command)

    assert tokens is not None
    assert rememberable_command(command, tokens) is False


@pytest.mark.parametrize(
    "command",
    [
        "time -f %e python x.py",
        "time -x ls",
        "nohup -k ls",
        "command -z ls",
        "env -Z rm -rf build",
        "env -iv rm -rf build",
    ],
)
def test_wrapper_with_unknown_option_is_not_rememberable(command: str) -> None:
    tokens = shell_tokens(command)

    assert tokens is not None
    assert rememberable_command(command, tokens) is False


@pytest.mark.parametrize(
    "command",
    ["echo $HOME", "rm -rf $HOME/x", "rm -rf $X", 'echo "$HOME"', "echo ${X:-y}", "echo `date`"],
)
def test_commands_with_variables_or_substitution_are_not_rememberable(command: str) -> None:
    tokens = shell_tokens(command)

    assert tokens is None or rememberable_command(command, tokens) is False


def test_hash_inside_a_word_is_not_a_comment(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    tokens = shell_tokens(f"echo foo#bar; rm -rf {outside}/x")

    assert tokens == ["echo", "foo#bar", ";", "rm", "-rf", f"{outside}/x"]
    assert _targets(workdir, boundary, f"echo foo#bar; rm -rf {outside}/x") == (
        (outside / "x").resolve(),
    )
    command = "echo a#b && python x.py"
    assert rememberable_command(command, shell_tokens(command) or []) is False


RESERVED_WORD_TEMPLATES = {
    "if": "if rm -rf {out}/x; then ls; fi",
    "elif": "if false; then ls; elif rm -rf {out}/x; then ls; fi",
    "while": "while rm -rf {out}/x; do ls; done",
    "until": "until rm -rf {out}/x; do ls; done",
    "for": "for f in a b; do rm -rf {out}/x; done",
    "case": "case x in a) rm -rf {out}/x;; esac",
    "select": "select f in a; do rm -rf {out}/x; done",
}


@pytest.mark.parametrize("keyword", sorted(RESERVED_WORD_TEMPLATES))
def test_shell_reserved_words_do_not_hide_delete_targets(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path, keyword: str
) -> None:
    command = RESERVED_WORD_TEMPLATES[keyword].format(out=outside)

    assert _targets(workdir, boundary, command) == ((outside / "x").resolve(),)


def test_auto_engine_asks_for_outside_targets_and_never_remembers_them(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    engine = ApprovalPolicyEngine(ApprovalPolicy.AUTO, boundary=boundary)
    inside = {"command": "rm -rf build"}
    target = (outside / "x").resolve()
    outside_call = {"command": f"rm -rf {outside}/x"}

    assert engine.action_for(RiskLevel.EXEC, "run_shell", inside) is ApprovalAction.ALLOW
    assert engine.action_for(RiskLevel.EXEC, "run_shell", outside_call) is ApprovalAction.ASK
    assert engine.requires_interrupt(RiskLevel.EXEC, "run_shell", outside_call) is True
    assert engine.path_threat("run_shell", outside_call) == ShellThreat(outside=(target,))
    assert engine.can_remember(RiskLevel.EXEC, "run_shell", outside_call) is False
    assert engine.remember(RiskLevel.EXEC, "run_shell", outside_call) is False
    assert engine.dangerous_reason(RiskLevel.EXEC, "run_shell", outside_call) is None


def test_auto_engine_ignores_targets_it_cannot_resolve(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    engine = ApprovalPolicyEngine(ApprovalPolicy.AUTO, boundary=boundary)
    redirect = f"echo x > {outside}/log"

    assert engine.path_threat("write_file", {"file_path": "../x"}) == ShellThreat()
    assert engine.path_threat("run_shell", {"command": 5}) == ShellThreat()
    assert engine.path_threat("run_shell", {"command": redirect, "cwd": 5}) == ShellThreat()
    assert engine.path_threat("run_shell", {"command": redirect, "cwd": str(outside)}) == (
        ShellThreat()
    )
    assert engine.action_for(RiskLevel.EXEC, "run_shell", {"command": "cd /x && echo hi"}) is (
        ApprovalAction.ALLOW
    )


def test_auto_engine_asks_for_undetermined_targets_and_never_remembers_them(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    engine = ApprovalPolicyEngine(ApprovalPolicy.AUTO, boundary=boundary)
    for command in ("rm -rf $X", "cd ~ && rm -rf .zshrc", "env -C ~ rm -rf .zshrc"):
        call = {"command": command}

        assert engine.action_for(RiskLevel.EXEC, "run_shell", call) is ApprovalAction.ASK, command
        assert engine.can_remember(RiskLevel.EXEC, "run_shell", call) is False, command
        assert engine.remember(RiskLevel.EXEC, "run_shell", call) is False, command
        assert engine.dangerous_reason(RiskLevel.EXEC, "run_shell", call) is None, command

    harmless = {"command": "cd $D && echo hi"}
    assert engine.path_threat("run_shell", harmless) == ShellThreat()
    assert engine.action_for(RiskLevel.EXEC, "run_shell", harmless) is ApprovalAction.ALLOW


def test_auto_engine_keeps_hard_denies_and_other_risks_unchanged(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    engine = ApprovalPolicyEngine(ApprovalPolicy.AUTO, boundary=boundary)

    assert engine.action_for(RiskLevel.READONLY, "read_file", {}) is ApprovalAction.ALLOW
    assert engine.action_for(RiskLevel.WRITE, "write_file", {}) is ApprovalAction.ALLOW
    assert engine.action_for(RiskLevel.NETWORK, "web_fetch", {}) is ApprovalAction.ALLOW
    assert engine.action_for(RiskLevel.EXEC, "run_shell", {"command": "sudo ls"}) is (
        ApprovalAction.DENY
    )


def test_ask_and_readonly_policies_do_not_use_outside_targets(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    call = {"command": f"rm -rf {outside}"}
    ask = ApprovalPolicyEngine(ApprovalPolicy.ASK, boundary=boundary)
    readonly = ApprovalPolicyEngine(ApprovalPolicy.READONLY, boundary=boundary)
    without_boundary = ApprovalPolicyEngine(ApprovalPolicy.AUTO)

    assert ask.path_threat("run_shell", call) == ShellThreat()
    assert ask.action_for(RiskLevel.EXEC, "run_shell", call) is ApprovalAction.ASK
    assert readonly.path_threat("run_shell", call) == ShellThreat()
    assert readonly.action_for(RiskLevel.EXEC, "run_shell", call) is ApprovalAction.DENY
    assert without_boundary.path_threat("run_shell", call) == ShellThreat()
    assert without_boundary.action_for(RiskLevel.EXEC, "run_shell", call) is ApprovalAction.ALLOW
