from __future__ import annotations

import os
import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from jackagent.security.paths import WorkspaceBoundary

OPERATOR_CHARS = "();<>|&"
GROUPING_WORDS = frozenset({"{", "}", "!"})
# 认识的重定向写法；出现表外操作符的命令不做这层判断。
REDIRECT_OPERATORS = frozenset({"<", ">", ">>", ">&", "<&", "<>", ">|", "<<", "<<<", "&>", "&>>"})
# 进程替换里的命令照常执行，按命令分隔符切开后单独判断。
PROCESS_SUBSTITUTION_OPERATORS = frozenset({"<(", ">("})
# 这些前缀只修饰执行方式，被修饰的命令仍按原样判断。
COMMAND_WRAPPERS = frozenset(
    {"command", "builtin", "exec", "nohup", "time", "!", "then", "else", "do"}
)
ENV_ARG_OPTIONS = frozenset({"-u", "-C", "-S", "--unset", "--chdir", "--split-string"})
# eval 的参数是代码，无法静态判断。
OPAQUE_COMMANDS = frozenset({"eval"})
CWD_CHANGING_COMMANDS = frozenset({"cd", "pushd", "popd"})
DELETE_COMMANDS = frozenset({"rm", "mv", "rmdir"})
HEREDOC_OPERATOR = "<<"
HERE_STRING_OPERATOR = "<<<"
FD_DUP_OPERATORS = frozenset({">&", "<&"})
SINK_REDIRECT_TARGETS = frozenset({"/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty"})
INTERPRETER_PROGRAMS = frozenset(
    {
        "sh",
        "bash",
        "zsh",
        "dash",
        "ksh",
        "fish",
        "csh",
        "tcsh",
        "env",
        "xargs",
        "eval",
        "exec",
        # source / . 执行脚本文件里的代码，与解释器同类。
        "source",
        ".",
        "python",
        "node",
        "deno",
        "bun",
        "perl",
        "ruby",
        "php",
        "lua",
        "rscript",
        "osascript",
        "powershell",
        "pwsh",
        "make",
        "cmake",
        "ninja",
        "npm",
        "npx",
        "pnpm",
        "yarn",
        "uv",
        "pip",
        "pip3",
        "cargo",
        "go",
        "pytest",
        # 其余解释器；R 经 program_name 小写后是 r。
        "pypy3",
        "ipython",
        "r",
        "tclsh",
        "expect",
        "julia",
        "java",
        "swift",
        # awk / sed / find 能执行命令或脚本，ssh 在远端执行命令。
        "awk",
        "gawk",
        "sed",
        "find",
        "ssh",
        # 容器与命名空间工具能在宿主或其他容器里执行命令。
        "docker",
        "podman",
        "kubectl",
        "nsenter",
        # 包管理器与构建工具的 run / exec 之类子命令执行任意代码。
        "poetry",
        "pdm",
        "hatch",
        "pipx",
        "conda",
        "mamba",
        "nix",
        "just",
        "bazel",
        "gradle",
        "mvn",
        "sbt",
        "rake",
    }
)
_PYTHON3_PROGRAM = re.compile(r"python3(?:\.\d+)*")
_SUBSTITUTION_PATTERN = re.compile(r"\$\(|`")
_ASSIGNMENT_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*", re.DOTALL)


@dataclass(frozen=True)
class Heredoc:
    terminator: str
    strip_tabs: bool = False


def shell_tokens(command: str) -> list[str] | None:
    """把命令切成 token，操作符单独成项；无法解析时返回 None。"""
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        return list(lexer)
    except ValueError:
        return None


def is_operator(token: str) -> bool:
    return bool(token) and all(char in OPERATOR_CHARS for char in token)


def is_redirect(token: str) -> bool:
    return is_operator(token) and ">" in token


def is_input_redirect(token: str) -> bool:
    return is_operator(token) and "<" in token and ">" not in token


def is_interpreter(word: str) -> bool:
    name = program_name(word)
    return name in INTERPRETER_PROGRAMS or _PYTHON3_PROGRAM.fullmatch(name) is not None


def program_name(word: str) -> str:
    # macOS 与 Windows 的程序名不区分大小写，Python3 与 python3 是同一个程序。
    return os.path.basename(word).lower()


def rememberable_command(command: str, tokens: Sequence[str]) -> bool:
    if not tokens or "\n" in command or _SUBSTITUTION_PATTERN.search(command) is not None:
        return False
    if any(is_operator(token) or token in GROUPING_WORDS for token in tokens):
        return False
    words = strip_command_wrappers(tokens)
    return (
        bool(words) and not _is_variable_program(tokens[0]) and not _is_variable_program(words[0])
    )


def _is_variable_program(word: str) -> bool:
    return "$" in word or is_interpreter(word)


def strip_command_wrappers(tokens: Sequence[str]) -> Sequence[str]:
    words = list(tokens)
    while words:
        name = program_name(words[0])
        if name == "env":
            words = _strip_env_options(words[1:])
        elif name in COMMAND_WRAPPERS:
            words = words[1:]
            while words and words[0].startswith("-"):
                words = words[1:]
        elif _ASSIGNMENT_PATTERN.fullmatch(words[0]):
            words = words[1:]
        else:
            break
    return words


def _strip_env_options(words: list[str]) -> list[str]:
    while words and (words[0].startswith("-") or _ASSIGNMENT_PATTERN.fullmatch(words[0])):
        takes_argument = words[0] in ENV_ARG_OPTIONS
        words = words[1:]
        if takes_argument:
            words = words[1:]
    return words


def outside_write_targets(
    command: str,
    *,
    cwd: Path,
    boundary: WorkspaceBoundary,
) -> tuple[Path, ...]:
    """找出命令里显式写出的、落在可写目录之外的 rm / mv / rmdir 操作数与 > / >> 目标。

    尽力而为：含命令替换、heredoc 正文、无法解析或改过目录的命令不做判断，返回空。
    """
    if _SUBSTITUTION_PATTERN.search(command) is not None:
        return ()
    targets: list[Path] = []
    pending: list[Heredoc] = []
    for line in logical_lines(command):
        if pending:
            if _ends_heredoc(line, pending[0]):
                pending.pop(0)
            continue
        tokens = shell_tokens(line)
        if tokens is None:
            return ()
        tokens, pending = _without_heredoc_intros(tokens)
        judged = _line_targets(tokens, cwd=cwd, boundary=boundary)
        if judged is None:
            return ()
        targets.extend(judged)
    return tuple(dict.fromkeys(targets))


def logical_lines(command: str) -> list[str]:
    """按引号之外的换行拆分命令；引号内与反斜杠后的换行保持原样。"""
    lines: list[str] = []
    current: list[str] = []
    quote = ""
    index = 0
    while index < len(command):
        char = command[index]
        if char == "\\" and quote != "'":
            if command[index : index + 2] == "\\\n":
                index += 2
                continue
            current.append(command[index : index + 2])
            index += 2
            continue
        if char == "\n" and not quote:
            lines.append("".join(current))
            current = []
            index += 1
            continue
        if not quote and char in "'\"":
            quote = char
        elif quote == char:
            quote = ""
        current.append(char)
        index += 1
    lines.append("".join(current))
    return lines


def _ends_heredoc(line: str, heredoc: Heredoc) -> bool:
    body = line.lstrip("\t") if heredoc.strip_tabs else line
    return body == heredoc.terminator


def _without_heredoc_intros(tokens: Sequence[str]) -> tuple[list[str], list[Heredoc]]:
    """去掉 heredoc 与 here-string 的引入部分，返回剩余 token 与按正文顺序排列的 heredoc。"""
    kept: list[str] = []
    heredocs: list[Heredoc] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        word = tokens[index + 1] if index + 1 < len(tokens) else ""
        if token == HEREDOC_OPERATOR:
            heredocs.append(Heredoc(word.removeprefix("-"), word.startswith("-")))
            index += 2
        elif token == HERE_STRING_OPERATOR:
            index += 2
        else:
            kept.append(token)
            index += 1
    return kept, heredocs


def _line_targets(
    tokens: Sequence[str],
    *,
    cwd: Path,
    boundary: WorkspaceBoundary,
) -> list[Path] | None:
    if any(is_operator(token) and not is_supported_operator(token) for token in tokens):
        return None
    targets: list[Path] = []
    for segment in _split_segments(tokens):
        if not segment:
            continue
        words = strip_command_wrappers(segment)
        if words and program_name(words[0]) in OPAQUE_COMMANDS | CWD_CHANGING_COMMANDS:
            return None
        targets.extend(_segment_targets(words, cwd=cwd, boundary=boundary))
    return targets


def _split_segments(tokens: Sequence[str]) -> list[list[str]]:
    segments: list[list[str]] = [[]]
    for token in tokens:
        if is_command_separator(token):
            segments.append([])
        else:
            segments[-1].append(token)
    return segments


def is_command_separator(token: str) -> bool:
    if token in GROUPING_WORDS or token in PROCESS_SUBSTITUTION_OPERATORS:
        return True
    return is_operator(token) and "<" not in token and ">" not in token


def is_supported_operator(token: str) -> bool:
    return is_command_separator(token) or token in REDIRECT_OPERATORS


def _segment_targets(
    words: Sequence[str],
    *,
    cwd: Path,
    boundary: WorkspaceBoundary,
) -> list[Path]:
    command = words[0] if words and not is_operator(words[0]) else ""
    name = program_name(command) if command else ""
    deletes = name in DELETE_COMMANDS
    operands: list[str] = []
    redirects: list[str] = []
    options_ended = False
    index = 1 if command else 0
    while index < len(words):
        token = words[index]
        if is_redirect(token) or is_input_redirect(token):
            target = words[index + 1] if index + 1 < len(words) else ""
            if _writes_file(token, target):
                redirects.append(target)
            index += 2
        elif _is_fd_number(words, index):
            index += 1
        elif not options_ended and token.startswith("-"):
            options_ended = token == "--"
            if deletes:
                operands.extend(_inline_move_targets(name, token))
            index += 1
        else:
            operands.append(token)
            index += 1
    explicit = [*redirects, *(operands if deletes else [])]
    resolved = (_resolve_target(raw, cwd) for raw in explicit)
    return [path for path in resolved if path is not None and not boundary.contains(path)]


def _inline_move_targets(name: str, option: str) -> list[str]:
    # mv 的 --target-directory=DIR 与 -tDIR 把目标写进了选项里。
    if name != "mv":
        return []
    if option.startswith("--target-directory="):
        return [option.partition("=")[2]]
    if option.startswith("-t") and len(option) > 2:
        return [option[2:]]
    return []


def _writes_file(operator: str, target: str) -> bool:
    if operator in FD_DUP_OPERATORS and (target.isdigit() or target == "-"):
        return False
    return ">" in operator and target not in SINK_REDIRECT_TARGETS


def _is_fd_number(words: Sequence[str], index: int) -> bool:
    if not words[index].isdigit() or index + 1 >= len(words):
        return False
    return is_redirect(words[index + 1]) or is_input_redirect(words[index + 1])


def _resolve_target(raw: str, cwd: Path) -> Path | None:
    home = str(Path.home())
    expanded = raw.replace("${HOME}", home).replace("$HOME", home)
    if "$" in expanded:
        return None
    try:
        path = Path(expanded).expanduser()
        if not path.is_absolute():
            path = cwd / path
        return path.resolve()
    except (OSError, RuntimeError, ValueError):
        return None
