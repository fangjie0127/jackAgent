from __future__ import annotations

from pathlib import Path

import pytest

from jackagent.security.paths import WorkspaceBoundary
from jackagent.security.policy import ApprovalAction, ApprovalPolicy, ApprovalPolicyEngine
from jackagent.security.shell import (
    INTERPRETER_PROGRAMS,
    is_interpreter,
    is_operator,
    logical_lines,
    outside_write_targets,
    rememberable_command,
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
    ("echo done # > {out}/f", "{out}/f"),
    ("time -f %e rm -rf {out}/x", "{out}/x"),
    ("time --format=%e rm -rf {out}/x", "{out}/x"),
    ("time -o timing.txt rm -rf {out}/x", "{out}/x"),
    ("command -p rm -rf {out}/x", "{out}/x"),
    ("command -- rm -rf {out}/x", "{out}/x"),
    ("env --chdir=/tmp rm -rf {out}/x", "{out}/x"),
    ("env --debug rm -rf {out}/x", "{out}/x"),
)

UNJUDGED_COMMANDS: tuple[str, ...] = (
    "echo 'unbalanced",
    'rm -rf "a',
    "echo `rm -rf /outside`",
    'echo "$(rm -rf /outside)"',
    "cd /x && rm -rf /outside",
    "rm -rf /outside; cd /x",
    "cd /x\nrm -rf /outside",
    "(cd /x && rm -rf /outside)",
    "popd\nrm -rf /outside",
    "cd /x\nthen rm -rf /outside",
    "CD /x && rm -rf /outside",
    "env cd /x && rm -rf /outside",
    "Pushd /x\nrm -rf /outside",
    "eval 'rm -rf /outside'",
    "EVAL 'rm -rf /outside'",
    "cat <<(rm -rf /outside)",
    "diff <(a)<(rm -rf /outside)",
    "sh -c 'rm -rf /outside'",
    "env sh -c 'rm -rf /outside'",
    "env -S 'rm -rf /outside'",
    "xargs rm -rf /outside",
    "busybox rm -rf /outside",
    "rm -rf $UNKNOWN/x",
    "for f in a b; do rm -rf $f; done",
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
    return outside_write_targets(command, cwd=workdir, boundary=boundary)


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
    assert logical_lines(command) == ['echo \'a\nb\' "c\nd" "it\'s"', "rm x", ""]
    assert logical_lines("rm -rf \\\n  build\necho done") == ["rm -rf   build", "echo done"]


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
        "rm -rf $UNKNOWN/x",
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


def test_relative_targets_resolve_against_call_cwd(
    workdir: Path, boundary: WorkspaceBoundary
) -> None:
    sub = workdir / "sub"
    sub.mkdir()

    assert outside_write_targets("rm -rf ../build", cwd=sub, boundary=boundary) == ()
    assert outside_write_targets("rm -rf ../build", cwd=workdir, boundary=boundary) == (
        (workdir.parent / "build").resolve(),
    )
    assert outside_write_targets("mv a.txt ../../moved.txt", cwd=sub, boundary=boundary) == (
        (workdir.parent / "moved.txt").resolve(),
    )


def test_extra_dirs_are_writable_and_readonly_dirs_are_not(workdir: Path, outside: Path) -> None:
    readonly = workdir.parent / "readonly"
    readonly.mkdir(exist_ok=True)
    boundary = WorkspaceBoundary.from_paths(workdir, extra_dirs=[outside], readonly_dirs=[readonly])

    assert _targets(workdir, boundary, f"rm -rf {outside}/x") == ()
    assert _targets(workdir, boundary, f"echo x > {readonly}/x") == ((readonly / "x").resolve(),)


@pytest.mark.parametrize("command", UNJUDGED_COMMANDS)
def test_unanalyzable_commands_are_never_judged(
    workdir: Path, boundary: WorkspaceBoundary, command: str
) -> None:
    assert _targets(workdir, boundary, command) == ()


def test_heredoc_body_is_skipped_but_surrounding_commands_are_judged(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    body = f"cat > out.sh <<'EOF'\nrm -rf {outside}/x\nEOF"
    redirected = f"cat <<EOF > {outside}/out.sh\nrm -rf x\nEOF"
    after = f"cat <<-'EOF'\n\trm -rf {outside}/x\n\tEOF\nmv a.txt {outside}/b.txt"

    assert _targets(workdir, boundary, body) == ()
    assert _targets(workdir, boundary, redirected) == ((outside / "out.sh").resolve(),)
    assert _targets(workdir, boundary, after) == ((outside / "b.txt").resolve(),)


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


def test_hash_is_not_treated_as_a_comment(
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
    assert engine.outside_targets("run_shell", outside_call) == (target,)
    assert engine.can_remember(RiskLevel.EXEC, "run_shell", outside_call) is False
    assert engine.remember(RiskLevel.EXEC, "run_shell", outside_call) is False
    assert engine.dangerous_reason(RiskLevel.EXEC, "run_shell", outside_call) is None


def test_auto_engine_ignores_targets_it_cannot_resolve(
    workdir: Path, boundary: WorkspaceBoundary, outside: Path
) -> None:
    engine = ApprovalPolicyEngine(ApprovalPolicy.AUTO, boundary=boundary)
    redirect = f"echo x > {outside}/log"

    assert engine.outside_targets("write_file", {"file_path": "../x"}) == ()
    assert engine.outside_targets("run_shell", {"command": 5}) == ()
    assert engine.outside_targets("run_shell", {"command": redirect, "cwd": 5}) == ()
    assert engine.outside_targets("run_shell", {"command": redirect, "cwd": str(outside)}) == ()
    assert engine.action_for(RiskLevel.EXEC, "run_shell", {"command": "cd /x && rm -rf /x"}) is (
        ApprovalAction.ALLOW
    )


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

    assert ask.outside_targets("run_shell", call) == ()
    assert ask.action_for(RiskLevel.EXEC, "run_shell", call) is ApprovalAction.ASK
    assert readonly.outside_targets("run_shell", call) == ()
    assert readonly.action_for(RiskLevel.EXEC, "run_shell", call) is ApprovalAction.DENY
    assert without_boundary.outside_targets("run_shell", call) == ()
    assert without_boundary.action_for(RiskLevel.EXEC, "run_shell", call) is ApprovalAction.ALLOW
