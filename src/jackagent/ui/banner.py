from __future__ import annotations

from jackagent import __version__
from jackagent.core.runner import SessionRuntime
from jackagent.security.trust import ProjectTrust, trust_status_label

LOGO = """\
        ██╗  █████╗   ██████╗ ██╗  ██╗
       ██║ ██╔══██╗ ██╔════╝ ██║ ██╔╝
       ██║ ███████║ ██║      █████╔╝
  ██   ██║ ██╔══██║ ██║      ██╔═██╗
  ╚█████╔╝ ██║  ██║ ╚██████╗ ██║  ██╗
   ╚════╝  ╚═╝  ╚═╝  ╚═════╝ ╚═╝  ╚═╝"""


def format_banner(runtime: SessionRuntime, project_trust: ProjectTrust | None) -> str:
    meta = runtime.session.meta
    lines = [
        LOGO,
        "",
        f"  jackAgent 交互式会话 · v{__version__} · 通用型 CLI Agent",
        (
            f"  模型 {runtime.model_name} · 模式 {runtime.mode.value} · "
            f"审批 {runtime.approval_policy.value} · 会话 {meta.id[:8]}"
        ),
        f"  工作区 {meta.cwd}",
        f"  项目配置 {trust_status_label(project_trust)}",
        "  输入 /help 查看命令，/exit 退出",
    ]
    return "\n".join(lines)
