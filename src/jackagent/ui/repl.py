from __future__ import annotations

import sys

from jackagent.config import ConfigError, ModelOption
from jackagent.core.model import ModelError
from jackagent.core.runner import SessionRuntime
from jackagent.core.session import SessionError, SessionStore, workspace_key
from jackagent.core.skills import Mode
from jackagent.security.policy import ApprovalError
from jackagent.ui.banner import format_banner
from jackagent.ui.prompt import HELP_TEXT, make_prompt_input
from jackagent.ui.prompt import InputFn as InputFn
from jackagent.security.trust import ProjectTrust, trust_status_label
from jackagent.ui.render import Renderer


def run_repl(
    runtime: SessionRuntime,
    renderer: Renderer,
    input_fn: InputFn | None = None,
    *,
    use_prompt_toolkit: bool = True,
    project_trust: ProjectTrust | None,
) -> None:
    interactive = input_fn is not None or (use_prompt_toolkit and sys.stdin.isatty())
    reader = input_fn if input_fn is not None else _make_input_fn(use_prompt_toolkit, runtime)
    renderer.human(format_banner(runtime))
    renderer.human(_status_line(runtime, project_trust))
    while True:
        line = reader(_prompt(runtime))
        if line is None:
            return
        text = line.strip()
        if not text:
            continue
        if text.startswith("/"):
            if _handle_command(runtime, renderer, text, reader, interactive=interactive):
                return
            continue
        try:
            for event in runtime.run_turn(text):
                renderer.on_event(event)
        except (ModelError, ApprovalError):
            continue


def _prompt(runtime: SessionRuntime) -> str:
    return f"jackagent ({runtime.model_name})> "


def _make_input_fn(use_prompt_toolkit: bool, runtime: SessionRuntime) -> InputFn:
def _status_line(runtime: SessionRuntime, project_trust: ProjectTrust | None) -> str:
    policy = runtime.approval_policy.value
    return f"审批策略：{policy} ｜ 项目配置：{trust_status_label(project_trust)}"


def _make_input_fn(use_prompt_toolkit: bool) -> InputFn:
    if use_prompt_toolkit and sys.stdin.isatty():
        return make_prompt_input(runtime)

    def plain_input(prompt: str) -> str | None:
        sys.stderr.write(prompt)
        sys.stderr.flush()
        line = sys.stdin.readline()
        if line == "":
            return None
        return line.rstrip("\n")

    return plain_input


def _handle_command(
    runtime: SessionRuntime,
    renderer: Renderer,
    text: str,
    reader: InputFn,
    *,
    interactive: bool,
) -> bool:
    parts = text.split(maxsplit=1)
    command = parts[0]
    argument = parts[1].strip() if len(parts) > 1 else ""
    if command == "/help":
        renderer.human(HELP_TEXT)
        return False
    if command == "/model":
        _handle_model(runtime, renderer, argument, reader, interactive=interactive)
        return False
    if command == "/mode":
        _handle_mode(runtime, renderer, argument)
        return False
    if command == "/tools":
        _list_tools(runtime, renderer)
        return False
    if command == "/sessions":
        if argument:
            _switch_session(runtime, renderer, argument)
        else:
            _list_sessions(runtime, renderer)
        return False
    if command == "/clear":
        _clear_session(runtime, renderer)
        return False
    if command == "/compact":
        _compact_session(runtime, renderer)
        return False
    if command in {"/exit", "/quit"}:
        return True
    renderer.error(f"未知命令：{command}，输入 /help 查看可用命令。")
    return False


def _handle_model(
    runtime: SessionRuntime,
    renderer: Renderer,
    argument: str,
    reader: InputFn,
    *,
    interactive: bool,
) -> None:
    options = runtime.model_options()
    if not argument:
        renderer.human(_format_model_options(runtime, options))
        if not interactive:
            renderer.human("使用 /model <编号|名称> 切换模型。")
            return
        renderer.human("输入编号或名称切换（仅当前会话，不写回配置）；直接回车取消。")
        choice = reader("选择模型编号或名称（回车取消）：")
        if choice is None:
            return
        argument = choice.strip()
        if not argument:
            return
    _select_model(runtime, renderer, options, argument)


def _format_model_options(runtime: SessionRuntime, options: list[ModelOption]) -> str:
    current = runtime.model_config
    key_width = max(len(option.key) for option in options)
    name_width = max(len(option.model_config.name) for option in options)
    lines = [f"当前模型：{runtime.model_name}（provider {current.provider}）", "可选模型："]
    for index, option in enumerate(options, start=1):
        marker = ""
        if option.key == current.provider and option.model_config.name == runtime.model_name:
            marker = "  当前"
        lines.append(
            f"  {index}. {option.key.ljust(key_width)}  "
            f"{option.model_config.name.ljust(name_width)}  "
            f"{option.source_label}{marker}"
        )
    return "\n".join(lines)


def _select_model(
    runtime: SessionRuntime,
    renderer: Renderer,
    options: list[ModelOption],
    argument: str,
) -> None:
    option: ModelOption | None
    if argument.isdigit():
        index = int(argument)
        if not 1 <= index <= len(options):
            renderer.error(f"无效的模型编号：{argument}，可选范围 1-{len(options)}。")
            return
        option = options[index - 1]
    else:
        option = next(
            (item for item in options if argument in {item.key, item.model_config.name}),
            None,
        )
    if option is None:
        try:
            runtime.set_model(argument)
        except ConfigError as exc:
            renderer.error(str(exc))
            return
        renderer.human(f"已切换到模型 {argument}（仅当前会话，不写回配置）。")
        return
    current = runtime.model_config
    if option.key == current.provider and option.model_config.name == runtime.model_name:
        renderer.human(f"当前已是模型 {runtime.model_name}（provider {option.key}）。")
        return
    try:
        runtime.switch_model(option.model_config)
    except ConfigError as exc:
        renderer.error(str(exc))
        return
    renderer.human(
        f"已切换到模型 {runtime.model_name}（provider {runtime.model_config.provider}，"
        "仅当前会话，不写回配置）。"
    )


def _handle_mode(runtime: SessionRuntime, renderer: Renderer, argument: str) -> None:
    if not argument:
        renderer.human(f"当前模式：{runtime.mode.value}；生效 Skill：{runtime.active_skill.value}")
        return
    try:
        mode = Mode(argument)
    except ValueError:
        renderer.error(f"无效的模式：{argument}，可选值：auto | code | office。")
        return
    runtime.set_mode(mode)
    renderer.human(f"已切换模式为 {mode.value}；生效 Skill：{runtime.active_skill.value}。")


def _list_tools(runtime: SessionRuntime, renderer: Renderer) -> None:
    lines = ["分组  工具  风险等级  启用状态"]
    for entry in runtime.registry.entries():
        state = "启用" if entry.enabled else "未启用"
        lines.append(f"{entry.meta.group}  {entry.meta.name}  {entry.meta.risk.value}  {state}")
    renderer.human("\n".join(lines))


def _list_sessions(runtime: SessionRuntime, renderer: Renderer) -> None:
    meta = runtime.session.meta
    sessions = SessionStore().list_sessions(
        workspace=workspace_key(meta.cwd, meta.workspace_extra_dirs)
    )
    if not sessions:
        renderer.human("当前 Workspace 暂无会话。")
        return
    lines: list[str] = []
    for session_meta in sessions:
        marker = "*" if session_meta.id == meta.id else " "
        lines.append(f"{marker} {session_meta.id}  {session_meta.model}  {session_meta.created_at}")
    renderer.human("\n".join(lines))


def _switch_session(runtime: SessionRuntime, renderer: Renderer, session_id: str) -> None:
    try:
        target = SessionStore().load(session_id)
    except SessionError as exc:
        renderer.error(str(exc))
        return
    current = runtime.session.meta
    current_key = workspace_key(current.cwd, current.workspace_extra_dirs)
    target_key = workspace_key(target.meta.cwd, target.meta.workspace_extra_dirs)
    if target_key != current_key:
        renderer.human(
            f"注意：会话 {target.meta.id} 的 Workspace 为 {target.meta.cwd}，与当前不同。"
        )
    runtime.switch_session(target)
    renderer.human(f"已切换到会话 {target.meta.id}。")


def _clear_session(runtime: SessionRuntime, renderer: Renderer) -> None:
    previous_id = runtime.session.meta.id
    new_session = runtime.clear_session()
    renderer.human(f"已开始新会话 {new_session.meta.id}，旧会话 {previous_id} 已保留。")


def _compact_session(runtime: SessionRuntime, renderer: Renderer) -> None:
    try:
        result = runtime.compact()
    except ModelError as exc:
        renderer.error(exc.message)
        return
    if result is None:
        renderer.human("当前会话轮数不足，无需压缩（至少保留最近 6 轮）。")
        return
    renderer.human(
        f"已压缩早期对话：{result.replaced_count} 条记录已替换为摘要。\n{result.content}"
    )
