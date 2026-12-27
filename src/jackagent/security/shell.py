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
    {
        "command",
        "builtin",
        "exec",
        "nohup",
        "time",
        "!",
        "then",
        "else",
        "do",
        # shell 保留字，真正的命令写在后面。
        "if",
        "elif",
        "while",
        "until",
        "for",
        "case",
        "select",
    }
)
# 包装命令的选项表：不带参数的选项、带一个参数的选项；表外的选项说明前缀剥不干净。
WRAPPER_OPTIONS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "command": (frozenset({"-p", "-v", "-V"}), frozenset()),
    "exec": (frozenset({"-c", "-l"}), frozenset({"-a"})),
    "nohup": (frozenset({"--help", "--version"}), frozenset()),
    "time": (
        frozenset(
            {
                "-a",
                "-v",
                "-q",
                "-p",
                "--append",
                "--verbose",
                "--quiet",
                "--portability",
                "--help",
                "--version",
            }
        ),
        frozenset({"-f", "-o", "--format", "--output"}),
    ),
}
ENV_FLAG_OPTIONS = frozenset({"-i", "-0", "-v", "--debug", "--help", "--version"})
ENV_ARG_OPTIONS = frozenset({"-u", "-C", "-S", "-P", "--unset", "--chdir", "--split-string"})
# 可以写成 --name=value 的 env 选项。
ENV_VALUE_OPTIONS = frozenset(
    {
        "--unset",
        "--chdir",
        "--split-string",
        "--debug",
        "--ignore-signal",
        "--block-signal",
        "--default-signal",
    }
)
# 改变目录（-C / --chdir）或把一个字符串拆成命令行（-S / --split-string）的 env 选项。
ENV_CHDIR_OPTIONS = frozenset({"-C", "--chdir"})
ENV_SPLIT_OPTIONS = frozenset({"-S", "--split-string"})
ENV_KNOWN_OPTIONS = ENV_FLAG_OPTIONS | ENV_ARG_OPTIONS | ENV_VALUE_OPTIONS
_NO_OPTIONS: tuple[frozenset[str], frozenset[str]] = (frozenset(), frozenset())
# 参数是代码或在当前 shell 里执行脚本，之后的目录无法静态判断；eval 的参数文本另按命令判断。
OPAQUE_COMMANDS = frozenset({"eval", "source", "."})
# 带 -c 时第一个操作数是代码串的 shell，这段代码另按命令判断。
SHELL_PROGRAMS = frozenset({"sh", "bash", "zsh", "dash", "ksh"})
# 这些 shell 里带一个参数的选项：-o / -O 是选项名，--rcfile / --init-file / --emulate 是文件或模式。
SHELL_ARGUMENT_OPTIONS = frozenset({"-o", "-O", "--rcfile", "--init-file", "--emulate"})
CWD_CHANGING_COMMANDS = frozenset({"cd", "pushd", "popd"})
CD_OPTIONS = frozenset({"-L", "-P", "--"})
DELETE_COMMANDS = frozenset({"rm", "mv", "rmdir"})
# 非选项参数就是要写入的文件。
WRITE_ARGUMENT_COMMANDS = frozenset({"tee"})
# 跟踪的可能目录上限；超过后按「判断不了」处理。
MAX_TRACKED_DIRS = 12
# 无法解析的命令里出现这些才要求审批。
_DESTRUCTIVE_TEXT = re.compile(r"(?<![\w-])(?:rm|mv|rmdir|tee)(?![\w-])|>")
# 没加引号的 heredoc（<<EOF、<<-EOF）正文里的命令替换会执行。
_UNQUOTED_HEREDOC = re.compile(r"<<-?\s*[A-Za-z_][A-Za-z0-9_]*")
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
_ASSIGNMENT_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*", re.DOTALL)


@dataclass(frozen=True)
class Heredoc:
    terminator: str
    strip_tabs: bool = False


@dataclass(frozen=True)
class LogicalLine:
    """引号之外的换行之间的一段原文。"""

    text: str
    # 词首 `#` 注释的开始位置；-1 表示没有注释。
    comment_at: int = -1
    # 这一段开头时还在上一段没闭合的反引号替换里。
    in_backticks: bool = False

    def without_comment(self) -> str:
        return self.text if self.comment_at < 0 else self.text[: self.comment_at]


def shell_tokens(command: str) -> list[str] | None:
    """把命令切成 token，操作符单独成项；无法解析时返回 None。

    `#` 在这里永远不是注释：词首的注释由 `logical_lines` 按原文截掉。
    $'…' 与 $"…" 先去掉 $，按普通引号处理。
    """
    try:
        lexer = shlex.shlex(_plain_quotes(command), posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        # Why: shlex 把任何位置的 `#` 都当注释，`a#b; rm` 的后半截会被整段吞掉；
        # 词首的注释由 logical_lines 按原文截掉。
        lexer.commenters = ""
        return list(lexer)
    except ValueError:
        return None


def is_operator(token: str) -> bool:
    return bool(token) and all(char in OPERATOR_CHARS for char in token)


def _plain_quotes(text: str) -> str:
    """去掉引号之外、没被反斜杠转义的 $'…' / $"…" 的 $，让 shlex 按普通引号处理。

    ANSI-C 引号 $'…' 与本地化引号 $"…" 的引号规则分别同 '…' 与 "…"，只是多了一个 $；
    引号里面的（如 "it's $'x'"）与反斜杠转义之后的 $ 是字面量，不动。
    """
    chars: list[str] = []
    quote = ""
    index = 0
    while index < len(text):
        char = text[index]
        if char == "\\" and quote != "'":
            chars.append(text[index : index + 2])
            index += 2
        elif quote:
            chars.append(char)
            index += 1
            if char == quote:
                quote = ""
        elif char in "'\"":
            quote = char
            chars.append(char)
            index += 1
        elif char == "$" and text[index + 1 : index + 2] in ("'", '"'):
            quote = text[index + 1]
            chars.append(quote)
            index += 2
        else:
            chars.append(char)
            index += 1
    return "".join(chars)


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
    if not tokens or "\n" in command or "$" in command or "`" in command:
        return False
    if any(is_operator(token) or token in GROUPING_WORDS for token in tokens):
        return False
    stripped = strip_command_wrappers(tokens)
    words = stripped.words
    return (
        stripped.clean
        and bool(words)
        and not _is_unpinned_program(tokens[0])
        and not _is_unpinned_program(words[0])
    )


def _is_unpinned_program(word: str) -> bool:
    # 程序名里带变量或路径分隔符时，实际执行什么取决于运行环境，不能按字面记住。
    return "$" in word or "/" in word or os.sep in word or is_interpreter(word)


@dataclass(frozen=True)
class StrippedCommand:
    words: Sequence[str]
    clean: bool


def strip_command_wrappers(tokens: Sequence[str]) -> StrippedCommand:
    """去掉 env、赋值与包装命令前缀；出现表外选项时 clean 为 False。"""
    words = list(tokens)
    clean = True
    while words:
        name = program_name(words[0])
        if name == "env":
            prefix = _env_options(words[1:])
            words, ok = list(prefix.words), prefix.clean
        elif name in COMMAND_WRAPPERS:
            flags, args = WRAPPER_OPTIONS.get(name, _NO_OPTIONS)
            words, ok = _strip_options(words[1:], flags, args)
        elif _ASSIGNMENT_PATTERN.fullmatch(words[0]):
            words, ok = words[1:], True
        else:
            break
        clean = clean and ok
    return StrippedCommand(words, clean)


@dataclass(frozen=True)
class EnvPrefix:
    """env 之后、真正的命令之前的部分。"""

    words: Sequence[str]
    clean: bool = True
    chdir: bool = False
    split_string: bool = False
    # -S / --split-string 的参数（env 会把它拆成命令行）。
    split_value: tuple[str, ...] = ()


def _env_options(words: Sequence[str]) -> EnvPrefix:
    clean = True
    chdir = False
    split_string = False
    split_value: tuple[str, ...] = ()
    index = 0
    while index < len(words):
        word = words[index]
        if _ASSIGNMENT_PATTERN.fullmatch(word):
            index += 1
            continue
        if not word.startswith("-") or word == "-":
            break
        names, takes_next, attached = _env_option(word)
        chdir = chdir or bool(names & ENV_CHDIR_OPTIONS)
        if not split_string and names & ENV_SPLIT_OPTIONS:
            split_string = True
            value = (
                [attached] if attached else ([] if not takes_next else words[index + 1 : index + 2])
            )
            split_value = tuple(value)
        clean = clean and names <= ENV_KNOWN_OPTIONS
        index += 2 if takes_next else 1
    return EnvPrefix(words[index:], clean, chdir, split_string, split_value)


def _env_option(word: str) -> tuple[set[str], bool, str]:
    """拆出一个 env 选项里的选项名、它是否把下一个 token 当作参数、以及连写在后面的参数。"""
    if word.startswith("--"):
        name, _, value = word.partition("=")
        return {name}, name in ENV_ARG_OPTIONS and not value, value
    names: set[str] = set()
    # 短选项可以连写（-iC）；带参数的短选项吃掉后面的字符，没有字符时吃掉下一个 token。
    for offset, char in enumerate(word[1:], start=1):
        names.add(f"-{char}")
        if f"-{char}" in ENV_ARG_OPTIONS:
            value = word[offset + 1 :]
            return names, not value, value
    return names, False, ""


def _strip_options(
    words: list[str],
    flags: frozenset[str],
    args: frozenset[str],
    value_options: frozenset[str] = frozenset(),
) -> tuple[list[str], bool]:
    clean = True
    index = 0
    while index < len(words):
        word = words[index]
        if word == "--":
            index += 1
            break
        if not word.startswith("-") or word == "-":
            break
        if word in args:
            index += 2
        elif word in flags or (word.startswith("--") and word.partition("=")[0] in value_options):
            index += 1
        else:
            clean = False
            index += 1
    return words[index:], clean


@dataclass(frozen=True)
class ShellThreat:
    """run_shell 命令里 auto 策略不能直接放行的删除与写入。"""

    # 已确认落在可写目录之外的目标。
    outside: tuple[Path, ...] = ()
    # 有删除或写入、但目标所在目录判断不了的操作：命令片段与原因。
    undetermined: tuple[str, ...] = ()


# 一段命令执行时可能的当前目录；None 表示判断不了。
_Dirs = tuple[Path | None, ...]
_UNDETERMINED: _Dirs = (None,)
# 换行紧跟在这些操作符之后只是续行，不是命令分隔符。
_LINE_CONTINUATIONS = frozenset({"&&", "||", "|", "|&"})
_SUBSTITUTION_START = re.compile(r"\$\(|`")
_MAX_SUBSTITUTION_DEPTH = 3
_MAX_SUMMARY = 120
_FUNCTION_BODY_REASON = "函数体要到调用时才执行，目录无法事先判断"
_UNDETERMINED_REASON = "当前目录无法判断"
_CONTINUED_REASON = "跨行的命令替换，当前目录无法判断"


def shell_threat(command: str, *, cwd: Path, boundary: WorkspaceBoundary) -> ShellThreat:
    """尽力而为地找出命令里不能直接放行的删除与写入。

    跟踪字面量 `cd` / `pushd`、括号子 shell 与花括号组。目录判断不了（目标是变量或命令替换、
    `cd -`、不带参数的 `pushd`、`popd`、`env -C`、`eval` / `source`、无法解析的命令）时，
    出现 rm / mv / rmdir / tee / 写重定向就归入 undetermined，没有这些操作则不判。
    eval 的参数文本、sh / bash / zsh / dash / ksh 带 -c 的代码串当作一段命令，
    从外层跟踪到的当前目录起再判断一遍。
    词首的 `#` 注释到行尾为止，判断之前截掉；heredoc 正文里的 `#` 不是注释。
    `$(` 或反引号替换跨行还没闭合时，后面各行里的删除与写入按目录判断不了处理。
    """
    return _analyse(command, (cwd,), boundary, 0).threat()


def _analyse(command: str, start: _Dirs, boundary: WorkspaceBoundary, depth: int) -> _Tracker:
    tracker = _Tracker(start, boundary, depth)
    pending: list[Heredoc] = []
    body_dirs: _Dirs = ()
    for line in logical_lines(command):
        if pending:
            tracker.substitutions(line.text, body_dirs)
            if _ends_heredoc(line.text, pending[0]):
                pending.pop(0)
            continue
        tracker.continue_substitution()
        text = line.without_comment()
        if line.in_backticks:
            # 这一行开头还在上一行没闭合的反引号里：到闭合的反引号为止是替换的正文，之后照常判断。
            end = _closing_backtick(text)
            inside, text = (text, "") if end < 0 else (text[:end], text[end + 1 :])
            tracker.flag_continued(inside)
            if not text:
                continue
        tokens = shell_tokens(text)
        if tokens is None or any(
            is_operator(token) and not is_supported_operator(token) for token in tokens
        ):
            tracker.unparseable(text)
            continue
        tokens, pending = _without_heredoc_intros(tokens)
        tracker.feed(tokens)
        if not (tokens and tokens[-1] in _LINE_CONTINUATIONS):
            tracker.separator(";")
        dirs = tracker.line_dirs()
        tracker.substitutions(text, dirs)
        body_dirs = dirs if _UNQUOTED_HEREDOC.search(text) is not None else ()
    return tracker


@dataclass(frozen=True)
class _Effect:
    """一条命令执行成功 / 失败之后的可能目录；改不了目录的命令两者相同。"""

    success: _Dirs
    failure: _Dirs
    changes_dir: bool = False


@dataclass(frozen=True)
class _Pipeline:
    # 管道第一个元素之前的状态；整条管道在子 shell 里执行，不改当前目录。
    entry: _Dirs
    ok: _Dirs
    failed: _Dirs
    connector: str | None


@dataclass(frozen=True)
class _Frame:
    # 括号子 shell 退出后恢复原目录；花括号组与函数体不恢复。
    isolating: bool
    brace: bool
    # 命令替换 `$(…)` 的内容：按原文交给 substitutions 判断，这里不当作直接执行的命令。
    substitution: bool
    entry: _Dirs
    list_start: _Dirs
    ok: _Dirs
    failed: _Dirs
    connector: str | None
    pipeline: _Pipeline | None
    reason: str


class _Tracker:
    """按 shell 语义跟踪执行到每一段命令时可能的当前目录。"""

    def __init__(self, start: _Dirs, boundary: WorkspaceBoundary, depth: int) -> None:
        self._boundary = boundary
        self._depth = depth
        # 当前 && / || 列表：开始时、到目前为止成功、停在这里（失败）三种情况的目录。
        self._list_start = start
        self._ok = start
        self._failed: _Dirs = ()
        self._connector: str | None = None
        self._pipeline: _Pipeline | None = None
        self._frames: list[_Frame] = []
        self._words: list[str] = []
        self._last_words: list[str] = []
        self._last_changes_dir = False
        self._judge_undetermined = False
        self._expect_function = False
        # 这一段开头时还没闭合的命令替换所在的层；None 表示不在跨行的替换里。
        self._continued: _Frame | None = None
        self._functions: set[str] = set()
        self._reason = ""
        self._pre: tuple[_Dirs, _Dirs, str | None] = (start, (), None)
        self._pre_entry = start
        self._line_entries: list[_Dirs] = []
        self._outside: list[Path] = []
        self._undetermined: list[str] = []

    def feed(self, tokens: Sequence[str]) -> None:
        self._line_entries = []
        for token in tokens:
            if is_command_separator(token):
                self.separator(token)
            else:
                self._words.append(token)

    def separator(self, token: str) -> None:
        self._finish()
        if token in ("&&", "||"):
            self._close_pipeline()
            self._connector = token
            # Why: `cd X || rm y` 里 rm 只在 cd 失败时执行，但目录两种可能都存在，按判断不了处理。
            self._judge_undetermined = token == "||" and self._last_changes_dir
        elif token.startswith("|"):
            self._start_pipeline()
        elif token == "()":
            # `name()` 是函数定义的开头，函数体到调用时才执行。
            header = self._last_words
            self._expect_function = len(header) == 1 and not is_operator(header[0])
            if self._expect_function:
                self._functions.add(header[0])
            return
        elif token == "{":
            self._push(isolating=self._expect_function, brace=True)
        elif token == "}":
            self._pop(brace=True)
        elif token.startswith("("):
            # `$(` 是命令替换：内容交给 substitutions 按原文判断，这里不当作直接执行的命令。
            substitution = bool(self._last_words) and self._last_words[-1].endswith("$")
            self._push(isolating=not self._expect_function, brace=False, substitution=substitution)
        elif token.startswith(")"):
            self._pop(brace=False)
        elif token != "!":
            self._end_list(background=token == "&")
        self._expect_function = False

    def unparseable(self, line: str) -> None:
        self._flag_text(line, "无法解析这条命令")
        self._words = []
        self._list_start = self._ok = _UNDETERMINED
        self._failed = ()
        self._connector = None
        self._pipeline = None
        self._reason = "上一条命令无法解析"

    def continue_substitution(self) -> None:
        """这一段开头还在上一段没闭合的 `$(…)` 里：最外层的那一层闭合之前都算跨行的替换。"""
        self._continued = next((frame for frame in self._frames if frame.substitution), None)

    def flag_continued(self, text: str) -> None:
        """跨行的反引号里的文字：带删除或写入时按目录判断不了处理。"""
        tokens = shell_tokens(text)
        if tokens is None or any(
            is_operator(token) and not is_supported_operator(token) for token in tokens
        ):
            self._flag_text(text, "跨行的命令替换")
            return
        self._judge_ops(tokens, _UNDETERMINED, _CONTINUED_REASON)

    def line_dirs(self) -> _Dirs:
        return _union(self._list_start, self._ok, self._failed, *self._line_entries)

    def threat(self) -> ShellThreat:
        return ShellThreat(
            tuple(dict.fromkeys(self._outside)), tuple(dict.fromkeys(self._undetermined))
        )

    def _finish(self) -> None:
        words, self._words = self._words, []
        self._last_words = words
        self._last_changes_dir = False
        if not words:
            return
        entry = self._entry()
        self._pre = (self._ok, self._failed, self._connector)
        self._pre_entry = entry
        self._line_entries.append(entry)
        # `cd X || rm y`：rm 按目录判断不了处理。
        judge_entry = _UNDETERMINED if self._judge_undetermined else entry
        self._judge_undetermined = False
        effect = self._judge(words, entry, judge_entry)
        self._last_changes_dir = effect.changes_dir
        self._complete(effect.success, effect.failure)

    def _judge(self, words: list[str], entry: _Dirs, judge_entry: _Dirs) -> _Effect:
        unchanged = _Effect(entry, entry)
        if self._in_substitution():
            if self._continued is not None:
                # 跨行的命令替换：替换里的命令可能已经在别的目录里执行。
                self._judge_ops(words, _UNDETERMINED, _CONTINUED_REASON)
            return unchanged
        if words[0] == "function" and len(words) == 2 and not is_operator(words[1]):
            self._functions.add(words[1])
            self._expect_function = True
            return unchanged
        peeled = _peel(words)
        if peeled.unparseable is not None:
            self._flag_text(peeled.text or " ".join(words), peeled.unparseable)
            return unchanged
        body = list(peeled.words)
        name = program_name(body[0]) if body and not is_operator(body[0]) else ""
        arguments = _arguments(body)
        if name in OPAQUE_COMMANDS or name in self._functions:
            if name == "eval":
                # eval 把参数用空格连起来再当作命令执行，目录是执行到这里时的目录。
                self._analyse_inner(" ".join(arguments), judge_entry, "嵌套的 eval 无法解析")
            # 本行自己的重定向属于外层 shell，照常判断：`eval 'echo x' > /etc/hosts`。
            self._judge_ops(body, judge_entry, self._reason or _UNDETERMINED_REASON)
            return self._unknown_dir(f"{name} 的内容无法静态判断", entry)
        if name in CWD_CHANGING_COMMANDS:
            return self._change_dir(name, body[1:], entry)
        if peeled.opaque_cwd is not None:
            # 命令在子进程里、于判断不了的目录中执行；shell 自己的当前目录不变。
            self._judge_ops(body, _UNDETERMINED, peeled.opaque_cwd)
            return unchanged
        if name in SHELL_PROGRAMS:
            code = _shell_code(arguments)
            if code is not None:
                self._analyse_inner(code, judge_entry, "嵌套的 shell 代码无法解析")
        self._judge_ops(body, judge_entry, self._reason or _UNDETERMINED_REASON)
        return unchanged

    def _in_substitution(self) -> bool:
        return bool(self._frames) and self._frames[-1].substitution

    def _entry(self) -> _Dirs:
        if self._connector == "&&":
            return self._ok
        if self._connector == "||":
            return self._failed or _UNDETERMINED
        if self._pipeline is not None:
            return self._pipeline.entry
        return self._list_start

    def _complete(self, success: _Dirs, failure: _Dirs) -> None:
        if self._connector == "&&":
            self._failed = _union(self._failed, self._ok)
            self._ok = success
        elif self._connector == "||":
            self._ok = _union(self._ok, success)
            self._failed = failure
        else:
            self._ok, self._failed = success, failure

    def _start_pipeline(self) -> None:
        if self._pipeline is not None:
            self._connector = "|"
            return
        ok, failed, connector = self._pre
        self._pipeline = _Pipeline(self._pre_entry, ok, failed, connector)
        self._ok, self._failed = ok, failed
        self._connector = "|"

    def _close_pipeline(self) -> None:
        pipeline, self._pipeline = self._pipeline, None
        if pipeline is None:
            return
        self._last_changes_dir = False
        self._ok, self._failed, self._connector = pipeline.ok, pipeline.failed, pipeline.connector
        self._complete(pipeline.entry, pipeline.entry)

    def _end_list(self, *, background: bool) -> None:
        self._close_pipeline()
        # `&` 之前的整个列表在后台子 shell 里执行，不改当前目录。
        final = self._list_start if background else _union(self._ok, self._failed)
        self._list_start = self._ok = final
        self._failed = ()
        self._connector = None

    def _push(self, *, isolating: bool, brace: bool, substitution: bool = False) -> None:
        function = self._expect_function
        entry = self._entry()
        self._frames.append(
            _Frame(
                isolating=isolating,
                brace=brace,
                substitution=substitution or self._in_substitution(),
                entry=entry,
                list_start=self._list_start,
                ok=self._ok,
                failed=self._failed,
                connector=self._connector,
                pipeline=self._pipeline,
                reason=self._reason,
            )
        )
        self._list_start = self._ok = _UNDETERMINED if function else entry
        self._failed = ()
        self._connector = None
        self._pipeline = None
        if function:
            self._reason = _FUNCTION_BODY_REASON

    def _pop(self, *, brace: bool) -> None:
        if not self._frames or self._frames[-1].brace is not brace:
            return
        self._close_pipeline()
        inner = _union(self._ok, self._failed)
        frame = self._frames.pop()
        if frame is self._continued:
            self._continued = None
        self._list_start, self._ok, self._failed = frame.list_start, frame.ok, frame.failed
        self._connector, self._pipeline = frame.connector, frame.pipeline
        self._reason = frame.reason
        self._last_changes_dir = False
        self._judge_undetermined = False
        if frame.isolating:
            self._complete(frame.entry, frame.entry)
        else:
            self._complete(inner, inner)

    def _change_dir(self, name: str, args: list[str], entry: _Dirs) -> _Effect:
        rest = list(args)
        physical = False
        if name == "popd":
            return self._unknown_dir("popd 回到哪个目录无法静态判断", entry)
        if name == "pushd":
            if not rest or rest[0].startswith(("-", "+")):
                return self._unknown_dir(f"{name} {rest[0] if rest else ''}".strip(), entry)
        else:
            if rest and rest[0] == "-":
                return self._unknown_dir("cd - 回到上一次目录", entry)
            # `--` 之后的都是操作数，不再按选项看。
            operands_only = False
            while rest and not operands_only and rest[0] in CD_OPTIONS:
                physical = physical or rest[0] == "-P"
                operands_only = rest[0] == "--"
                rest = rest[1:]
            if not operands_only and rest and rest[0].startswith("-") and rest[0] != "-":
                # 表外选项：这个 shell 认不认说不准，按判断不了处理。
                return self._unknown_dir(f"cd {rest[0]} 的选项无法静态判断", entry)
        # 多出来的操作数让 cd 报错，或者像 zsh 那样改名后仍然切换：成功与失败两种结果都保留。
        extra = len(rest) > 1
        rest = rest[:1]
        target = rest[0] if rest else ("~" if name == "cd" else "")
        if "$" in target or "`" in target:
            return self._unknown_dir(f"{name} 的目标是变量或命令替换", entry)
        try:
            expanded = Path(target).expanduser()
        except RuntimeError:
            return self._unknown_dir(f"{name} 的目标 {target} 无法解析", entry)
        if expanded.is_absolute():
            success: _Dirs = (_normalize(expanded),)
        else:
            success = tuple(None if base is None else _normalize(base / expanded) for base in entry)
        if physical:
            success = tuple(_physical(path) for path in success)
        if extra:
            success = _union(success, entry)
        self._reason = ""
        return _Effect(_union(success), entry, changes_dir=True)

    def _unknown_dir(self, reason: str, entry: _Dirs) -> _Effect:
        self._reason = reason
        return _Effect(_UNDETERMINED, entry, changes_dir=True)

    def _judge_ops(self, words: Sequence[str], cwds: _Dirs, reason: str) -> None:
        targets = _write_targets(words)
        if not targets:
            return
        text = _shorten(" ".join(words))
        for raw in targets:
            expanded = _expand_home(raw)
            if "$" in expanded or "`" in expanded:
                self._undetermined.append(f"{text}（目标含变量或命令替换，无法确定）")
                continue
            try:
                path = Path(expanded).expanduser()
            except RuntimeError:
                self._undetermined.append(f"{text}（目标 {raw} 无法解析）")
                continue
            if path.is_absolute():
                candidates: _Dirs = (path,)
            else:
                candidates = tuple(None if base is None else base / path for base in cwds)
            undetermined = False
            for candidate in candidates:
                resolved = None if candidate is None else _physical(_normalize(candidate))
                if resolved is None:
                    undetermined = True
                elif not self._boundary.contains(resolved):
                    self._outside.append(resolved)
            if undetermined:
                self._undetermined.append(f"{text}（{reason}）")

    def _flag_text(self, text: str, why: str) -> None:
        if _DESTRUCTIVE_TEXT.search(text) is not None:
            self._undetermined.append(f"{_shorten(text.strip())}（{why}，目标目录无法判断）")

    def _analyse_inner(self, code: str, dirs: _Dirs, why: str) -> None:
        """把一段嵌套的命令文本（命令替换、eval 的参数、shell -c 的代码）从 dirs 起再判断一遍。"""
        if self._depth >= _MAX_SUBSTITUTION_DEPTH:
            self._flag_text(code, why)
            return
        for base in dirs:
            inner = _analyse(code, (base,), self._boundary, self._depth + 1).threat()
            self._outside.extend(inner.outside)
            self._undetermined.extend(inner.undetermined)

    def substitutions(self, text: str, dirs: _Dirs) -> None:
        if _SUBSTITUTION_START.search(text) is None:
            return
        for body in _substitution_bodies(text):
            self._analyse_inner(body, dirs, "嵌套的命令替换无法解析")


# 词首的 `#` 到行尾是注释：行首，或者没有加引号的空白、`;` `|` `&`、独立的括号之后。
# 拿不准的位置（`{` `}` `<` `>`、引号、反引号、`${…}`、转义之后的 `#`）都不当注释。
_BLANKS = " \t"
_WORD_ENDING_OPERATORS = ";|&"
# 这些字符之后的括号属于同一个词（命令替换、进程替换），不结束前面的词。
_PAREN_PREFIXES = "$<>"


class _CommentTracker:
    """逐字跟踪引号、反引号、`${…}` 与括号，判断一个 `#` 是不是词首注释的开头。"""

    def __init__(self) -> None:
        # 没有闭合的引号；引号里的换行不是命令分隔符。
        self.quote = ""
        # 引号之外没闭合的反引号；反引号里的换行照常分段，正文按跨行的命令替换处理。
        self.backtick_open = False
        self._braces = 0
        # 每层括号是不是独立的操作符。
        self._parens: list[bool] = []
        # 上一个空白或操作符之后是否已经开始一个词。
        self._started = False

    def new_line(self) -> None:
        self._started = False

    def escaped(self) -> None:
        self._started = True

    def quoted(self, char: str) -> None:
        if char == self.quote:
            self.quote = ""

    def feed(self, char: str, before: str) -> bool:
        """记下一个引号之外、没有转义的字符，返回它是否开始了一段注释。"""
        comment = char == "#" and not (self._started or self._braces or self.backtick_open)
        self._started = char not in _BLANKS and char not in _WORD_ENDING_OPERATORS
        if char in "'\"":
            self.quote = char
        elif char == "`":
            self.backtick_open = not self.backtick_open
        elif not self.backtick_open:
            self._braces += char == "{" and before == "$"
            self._braces -= char == "}" and self._braces > 0
            if char == "(":
                inner = before in _PAREN_PREFIXES
                self._parens.append(not inner)
                self._started = inner
            elif char == ")" and self._parens:
                self._started = not self._parens.pop()
        return comment


def logical_lines(command: str) -> list[LogicalLine]:
    """按引号之外的换行拆分命令，并标出每段里词首 `#` 注释的开始位置。

    引号内与反斜杠后的换行保持原样；注释里的反斜杠不续行，换行之后的下一行照常判断。
    heredoc 的正文按原文逐行数到结束符那一行为止，不跟踪引号；找不到结束符时后面全部是正文。
    每一段标出它开头时是否还在上一段没闭合的反引号替换里。
    """
    lines: list[LogicalLine] = []
    pending: list[Heredoc] = []
    current: list[str] = []
    comment_at = -1
    tracker = _CommentTracker()
    index = 0
    in_backticks = False

    def close_line() -> None:
        nonlocal in_backticks
        line = LogicalLine("".join(current), comment_at, in_backticks)
        lines.append(line)
        pending.extend(_heredocs_after(line))
        in_backticks = tracker.backtick_open

    while index < len(command):
        if pending:
            end = command.find("\n", index)
            body = command[index:] if end < 0 else command[index:end]
            lines.append(LogicalLine(body))
            if _ends_heredoc(body, pending[0]):
                pending.pop(0)
            index = len(command) if end < 0 else end + 1
            continue
        char = command[index]
        if comment_at >= 0:
            if char == "\n":
                close_line()
                current, comment_at = [], -1
                tracker.new_line()
            else:
                current.append(char)
            index += 1
        elif char == "\\" and tracker.quote != "'":
            pair = command[index : index + 2]
            if pair == "\\\n":
                index += 2
                continue
            current.append(pair)
            tracker.escaped()
            index += 2
        elif char == "\n" and not tracker.quote:
            close_line()
            current = []
            tracker.new_line()
            index += 1
        else:
            current.append(char)
            index += 1
            if tracker.quote:
                tracker.quoted(char)
            elif tracker.feed(char, command[index - 2] if index > 1 else ""):
                comment_at = sum(len(part) for part in current) - 1
    # 结尾落在 heredoc 正文里时正文已经逐行交出，不再补一个空段。
    if not pending:
        close_line()
    return lines


def _heredocs_after(line: LogicalLine) -> list[Heredoc]:
    """这一段引入的 heredoc，正文按这个顺序排在它后面；无法解析的段当作没有。"""
    tokens = shell_tokens(line.without_comment())
    if tokens is None or any(
        is_operator(token) and not is_supported_operator(token) for token in tokens
    ):
        return []
    return _without_heredoc_intros(tokens)[1]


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


@dataclass(frozen=True)
class _Peeled:
    words: Sequence[str]
    # 命令在判断不了的目录里执行（env -C / --chdir）的原因。
    opaque_cwd: str | None = None
    # 无法按字面判断时的说明，以及用来检查是否有删除或写入的文本。
    unparseable: str | None = None
    text: str = ""


def _peel(words: Sequence[str]) -> _Peeled:
    """去掉 env、赋值与包装命令前缀；env -C 之后命令的目录与 env -S 的参数无法判断。"""
    rest = list(words)
    opaque: str | None = None
    while rest:
        name = program_name(rest[0])
        if name == "env":
            prefix = _env_options(rest[1:])
            if prefix.split_string:
                return _Peeled(
                    (),
                    unparseable="env -S 把字符串拆成命令，无法静态判断",
                    text=" ".join(("env -S", *prefix.split_value)),
                )
            if prefix.chdir:
                opaque = opaque or "env -C / --chdir 改变了命令所在的目录"
            rest = list(prefix.words)
        elif name in COMMAND_WRAPPERS:
            flags, args = WRAPPER_OPTIONS.get(name, _NO_OPTIONS)
            rest, _ = _strip_options(rest[1:], flags, args)
        elif _ASSIGNMENT_PATTERN.fullmatch(rest[0]):
            rest = rest[1:]
        else:
            break
    return _Peeled(rest, opaque)


def _arguments(words: Sequence[str]) -> list[str]:
    """一条简单命令里程序名之后的参数：去掉重定向操作符、它们的目标与 fd 号。"""
    arguments: list[str] = []
    index = 1
    while index < len(words):
        token = words[index]
        if is_redirect(token) or is_input_redirect(token):
            index += 2
        elif _is_fd_number(words, index):
            index += 1
        else:
            arguments.append(token)
            index += 1
    return arguments


def _shell_code(arguments: Sequence[str]) -> str | None:
    """sh / bash / zsh / dash / ksh 带 -c 时的代码串：选项之后的第一个操作数。

    -c 只是开关，后面还能跟别的选项；`-` 与 `--` 结束选项。执行脚本文件或从标准输入读时返回 None。
    """
    takes_code = False
    index = 0
    while index < len(arguments):
        token = arguments[index]
        if token in ("-", "--"):
            index += 1
            break
        if not token or token[0] not in "-+":
            break
        if token.startswith("--"):
            # 带一个参数的长选项占下一个参数，--opt=arg 连写时不占。
            name, equals, _ = token.partition("=")
            index += 2 if name in SHELL_ARGUMENT_OPTIONS and not equals else 1
            continue
        # 短选项可以连写（-lc、-xc、-co pipefail）：c 是开关，o / O 带一个参数。
        index += 1
        for offset, char in enumerate(token[1:], start=1):
            if char == "c":
                takes_code = True
            elif char in "oO":
                # 参数连写在后面时这个选项串到此为止，没有连写时占下一个参数。
                index += int(offset + 1 == len(token))
                break
    if takes_code:
        return arguments[index] if index < len(arguments) else ""
    return None


def _write_targets(words: Sequence[str]) -> list[str]:
    """rm / mv / rmdir 的操作数、tee 的文件参数与写重定向的目标（解析前的原文）。"""
    command = words[0] if words and not is_operator(words[0]) else ""
    name = program_name(command) if command else ""
    deletes = name in DELETE_COMMANDS
    takes_paths = deletes or name in WRITE_ARGUMENT_COMMANDS
    targets: list[str] = []
    options_ended = False
    index = 1 if command else 0
    while index < len(words):
        token = words[index]
        if is_redirect(token) or is_input_redirect(token):
            target = words[index + 1] if index + 1 < len(words) else ""
            if target and _writes_file(token, target):
                targets.append(target)
            index += 2
        elif _is_fd_number(words, index):
            index += 1
        elif not options_ended and token.startswith("-"):
            options_ended = token == "--"
            if deletes:
                targets.extend(_inline_move_targets(name, token))
            index += 1
        else:
            # tee /dev/null 与重定向到 /dev/null 一样只是丢弃输出；
            # rm / mv / rmdir 的操作数不是 sink，照常算目标。
            if takes_paths and (deletes or token not in SINK_REDIRECT_TARGETS):
                targets.append(token)
            index += 1
    return targets


def is_command_separator(token: str) -> bool:
    if token in GROUPING_WORDS or token in PROCESS_SUBSTITUTION_OPERATORS:
        return True
    return is_operator(token) and "<" not in token and ">" not in token


def is_supported_operator(token: str) -> bool:
    return is_command_separator(token) or token in REDIRECT_OPERATORS


def _substitution_bodies(text: str) -> list[str]:
    """找出命令替换 `$(…)` 与反引号里的内容；单引号里与反斜杠转义的不算。"""
    bodies: list[str] = []
    quote = ""
    index = 0
    while index < len(text):
        char = text[index]
        if char == "\\" and quote != "'":
            index += 2
        elif char == "'":
            quote = "'"
            index += 1
        elif quote == "'":
            if char == "'":
                quote = ""
            index += 1
        elif char == '"':
            quote = "" if quote == '"' else '"'
            index += 1
        elif char == "`":
            end = text.find("`", index + 1)
            end = len(text) if end == -1 else end
            bodies.append(text[index + 1 : end])
            index = end + 1
        elif text.startswith("$(", index):
            end = _close_substitution(text, index + 2)
            bodies.append(text[index + 2 : end])
            index = end + 1
        else:
            index += 1
    return bodies


def _close_substitution(text: str, start: int) -> int:
    depth = 1
    for index in range(start, len(text)):
        if text[index] == "(":
            depth += 1
        elif text[index] == ")":
            depth -= 1
            if depth == 0:
                return index
    return len(text)


def _closing_backtick(text: str) -> int:
    """跨行的反引号替换在这一段里闭合的位置；反斜杠转义的不算，没有闭合时返回 -1。"""
    index = text.find("`")
    while index > 0 and text[index - 1] == "\\":
        index = text.find("`", index + 1)
    return index


def _union(*groups: _Dirs) -> _Dirs:
    merged: list[Path | None] = []
    for group in groups:
        for item in group:
            if item not in merged:
                merged.append(item)
    # 可能的目录太多时不再逐个跟踪，按「判断不了」处理。
    if len(merged) >= MAX_TRACKED_DIRS:
        del merged[MAX_TRACKED_DIRS - 1 :]
        if None not in merged:
            merged.append(None)
    return tuple(merged) or _UNDETERMINED


def _normalize(path: Path) -> Path:
    return Path(os.path.normpath(str(path)))


def _physical(path: Path | None) -> Path | None:
    if path is None:
        return None
    try:
        return path.resolve()
    except (OSError, RuntimeError, ValueError):
        return None


def _expand_home(raw: str) -> str:
    home = str(Path.home())
    return raw.replace("${HOME}", home).replace("$HOME", home)


def _shorten(text: str) -> str:
    return text if len(text) <= _MAX_SUMMARY else text[:_MAX_SUMMARY] + "…"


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
