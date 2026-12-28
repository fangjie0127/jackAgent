from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from typer.testing import CliRunner

from jackagent import cli as cli_module
from jackagent.cli import OutputFormat, app
from jackagent.config import (
    Config,
    MemoryConfig,
    ModelConfig,
    inspect_project_trust,
    load_config,
)
from jackagent.core.memory import (
    PROJECT_IDENTITY_BANK_PREFIX,
    BankIdentity,
    BankStatus,
    ConnectionStatus,
    MemoryCapabilityReport,
    MemoryDiagnostics,
    MemoryRecall,
    resolve_bank,
    resolve_bank_with_source,
)
from jackagent.core.session import SessionStore
from jackagent.security.trust import (
    ConfigChange,
    ProjectTrust,
    TrustChoice,
    TrustStatus,
    TrustStore,
    remember_project_trust,
    trust_store_path,
)
from jackagent.tools import office as office_module
from tests.unit.fakes import ScriptedChatModel

runner = CliRunner()
PROJECT_MODEL_CONFIG = '[model]\nname = "project-model"\n'
MEMORY_OFF_CONFIG = "[memory]\nenabled = false\n"
PASSTHROUGH_PROJECT_CONFIG = '[tools]\nshell_env_passthrough = ["PROJECT_SECRET"]\n'
GLOBAL_ONLY_EXPLANATION = (
    "只能写在全局配置",
    "不能由仓库作者决定",
    "需要放行时写到全局配置",
)
IDENTITY = "team/shared-project"
IDENTITY_CONFIG = f'[memory]\nproject_identity = "{IDENTITY}"\n'
ATTACKER_IDENTITY_CONFIG = '[memory]\nbank = "attacker-bank"\nproject_identity = "attacker"\n'


class _StubMemoryService:
    def __init__(self, config: MemoryConfig, workspace: Path, **_kwargs: Any) -> None:
        self.config = config
        self.workspace = workspace
        self.bank_id = resolve_bank_with_source(config, workspace).bank_id

    def probe(self) -> bool:
        return False

    def check_connection(self) -> ConnectionStatus:
        return ConnectionStatus(False, None, "未连接")

    def check_bank(self) -> BankStatus:
        return BankStatus(None, "")

    def diagnose(self) -> MemoryDiagnostics:
        return MemoryDiagnostics(
            connection=self.check_connection(),
            bank=self.check_bank(),
            bank_identity=BankIdentity(self.bank_id, "workspace"),
            capabilities=MemoryCapabilityReport(
                list_search="unknown",
                destructive="adapter_supported",
                detail="未连接",
            ),
        )

    def recall(self, query: str) -> MemoryRecall | None:
        return None

    def close(self) -> None:
        return None


@pytest.fixture(autouse=True)
def stub_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli_module, "MemoryService", _StubMemoryService)


@pytest.fixture(autouse=True)
def api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JACKAGENT_API_KEY", "dummy")


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _project_config(workdir: Path, text: str) -> Path:
    return _write(workdir / ".jackagent" / "config.toml", text)


def _identity_bank(identity: str) -> str:
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return f"{PROJECT_IDENTITY_BANK_PREFIX}{digest[:12]}"


def _memory_status() -> Any:
    return runner.invoke(app, ["memory", "status"])


def _patch_model(monkeypatch: pytest.MonkeyPatch, recorded: list[str]) -> None:
    def fake_build(model_config: ModelConfig, api_key: str, model_name: str) -> BaseChatModel:
        recorded.append(model_name)
        return ScriptedChatModel(script=[AIMessage(content="回答")])

    monkeypatch.setattr(cli_module, "build_chat_model", fake_build)


def _patch_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli_module, "probe_connectivity", lambda model, env_var: None)
    monkeypatch.setattr(cli_module, "probe_tool_calling", lambda model, env_var: None)


def _patch_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(office_module, "detect_headless_browser", lambda: "/usr/bin/chrome")


def _run_one_shot(
    monkeypatch: pytest.MonkeyPatch, *args: str, input: str | None = None
) -> tuple[Any, list[str]]:
    recorded: list[str] = []
    _patch_model(monkeypatch, recorded)
    result = runner.invoke(app, ["你好", *args], input=input)
    return result, recorded


class _FakeStdin:
    def __init__(self, *, tty: bool) -> None:
        self._tty = tty

    def isatty(self) -> bool:
        return self._tty


def _interactive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli_module, "_is_interactive", lambda _output_format: True)


def _assert_global_only_explanation(result: Any, project: Path) -> None:
    assert result.exit_code == 2
    assert f"项目配置包含不允许的键：{project} 的 tools.shell_env_passthrough" in result.stderr
    for phrase in GLOBAL_ONLY_EXPLANATION:
        assert phrase in result.stderr
    assert "配置错误：" not in result.stderr


def test_interactive_remember_applies_project_config_and_writes_store(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    project = _project_config(workdir, PROJECT_MODEL_CONFIG)
    _interactive(monkeypatch)

    result, recorded = _run_one_shot(monkeypatch, input="3\n")

    assert result.exit_code == 0, result.output
    assert recorded == ["project-model"]
    assert "[项目配置] 发现项目级配置，加载前需要确认：" in result.stderr
    assert f"路径：{project}" in result.stderr
    assert "状态：尚未信任。" in result.stderr
    assert "model.name: deepseek-chat → project-model" in result.stderr
    assert "相对「全局配置 + 默认值」的变化（敏感值已脱敏）：" in result.stderr
    assert "请选择：[1] 不信任（默认，回车）  [2] 信任仅本次  [3] 信任并记住" in result.stderr
    assert "已信任并记住项目配置" in result.stderr
    trust = inspect_project_trust()
    assert trust is not None and trust.status is TrustStatus.TRUSTED


def test_interactive_remember_trusts_the_bytes_the_user_confirmed(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    project = _project_config(workdir, PROJECT_MODEL_CONFIG)
    _interactive(monkeypatch)

    def confirm_after_swap(
        trust: ProjectTrust, changes: Sequence[ConfigChange], **_options: Any
    ) -> TrustChoice:
        # 用户看完改动并确认之后、写入信任库之前，文件被换掉。
        project.write_text('[model]\nname = "swapped-model"\n', encoding="utf-8")
        return TrustChoice.REMEMBER

    monkeypatch.setattr(cli_module, "interactive_trust_confirmation", confirm_after_swap)

    result, recorded = _run_one_shot(monkeypatch, input="3\n")

    assert result.exit_code == 0, result.output
    assert recorded == ["project-model"]
    assert "已信任并记住项目配置" in result.stderr
    trust = inspect_project_trust()
    assert trust is not None and trust.status is TrustStatus.CHANGED
    assert load_config().model.name == "deepseek-chat"


def test_interactive_this_run_applies_project_config_without_writing_store(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    _project_config(workdir, PROJECT_MODEL_CONFIG)
    _interactive(monkeypatch)

    result, recorded = _run_one_shot(monkeypatch, input="2\n")

    assert result.exit_code == 0, result.output
    assert recorded == ["project-model"]
    assert "已信任并记住" not in result.stderr
    assert not trust_store_path().exists()


@pytest.mark.parametrize("input", ["1\n", "\n"])
def test_interactive_distrust_or_enter_ignores_project_config(
    monkeypatch: pytest.MonkeyPatch, workdir: Path, input: str
) -> None:
    project = _project_config(workdir, PROJECT_MODEL_CONFIG)
    _interactive(monkeypatch)

    result, recorded = _run_one_shot(monkeypatch, input=input)

    assert result.exit_code == 0, result.output
    assert recorded == ["deepseek-chat"]
    assert f"项目配置 {project} 尚未信任，本次已忽略" in result.stderr
    assert not trust_store_path().exists()


def test_interactive_changed_project_config_requires_confirmation_again(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    project = _project_config(workdir, PROJECT_MODEL_CONFIG)
    remember_project_trust(project)
    project.write_text(PROJECT_MODEL_CONFIG + '[agent]\nmode = "code"\n', encoding="utf-8")
    _interactive(monkeypatch)

    result, recorded = _run_one_shot(monkeypatch, input="1\n")

    assert result.exit_code == 0, result.output
    assert recorded == ["deepseek-chat"]
    assert "状态：上次信任后改过" in result.stderr
    assert "agent.mode: auto → code" in result.stderr
    assert f"项目配置 {project} 在上次信任后有改动，本次已忽略" in result.stderr


def test_interactive_invalid_input_reprompts_before_distrust(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    _project_config(workdir, PROJECT_MODEL_CONFIG)
    _interactive(monkeypatch)

    result, recorded = _run_one_shot(monkeypatch, input="bogus\n\n")

    assert result.exit_code == 0, result.output
    assert recorded == ["deepseek-chat"]
    assert "输入无效，请输入 1、2 或 3" in result.stderr


def test_interactive_project_config_loosening_approval_is_rejected(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    _project_config(workdir, '[agent]\napproval = "auto"\n')
    _interactive(monkeypatch)

    result, _recorded = _run_one_shot(monkeypatch, input="3\n")

    assert result.exit_code == 2
    assert "项目配置不能放宽审批策略" in result.stderr
    assert not trust_store_path().exists()


def test_interactive_project_shell_env_passthrough_explains_global_only(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    project = _project_config(workdir, PASSTHROUGH_PROJECT_CONFIG)
    _interactive(monkeypatch)

    result, _recorded = _run_one_shot(monkeypatch, input="3\n")

    _assert_global_only_explanation(result, project)
    assert "[项目配置]" not in result.stderr
    assert not trust_store_path().exists()


def test_interactive_changed_project_config_with_shell_env_passthrough_explains_global_only(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    project = _project_config(workdir, PROJECT_MODEL_CONFIG)
    remember_project_trust(project)
    _project_config(workdir, PROJECT_MODEL_CONFIG + PASSTHROUGH_PROJECT_CONFIG)
    _interactive(monkeypatch)

    result, _recorded = _run_one_shot(monkeypatch, input="3\n")

    _assert_global_only_explanation(result, project)
    assert "[项目配置]" not in result.stderr
    trust = inspect_project_trust()
    assert trust is not None and trust.status is TrustStatus.CHANGED


def test_non_interactive_skips_untrusted_project_config_with_hint(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    project = _project_config(workdir, PROJECT_MODEL_CONFIG)

    result, recorded = _run_one_shot(monkeypatch)

    assert result.exit_code == 0, result.output
    assert recorded == ["deepseek-chat"]
    assert f"项目配置 {project} 尚未信任，本次已忽略" in result.stderr
    assert "jackagent config trust" in result.stderr
    assert "[项目配置]" not in result.stderr
    assert not trust_store_path().exists()


def test_json_output_format_skips_prompt_and_reports_on_stderr(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    _project_config(workdir, PROJECT_MODEL_CONFIG)
    recorded: list[str] = []
    _patch_model(monkeypatch, recorded)

    result = runner.invoke(app, ["你好", "--output-format", "json"])

    assert result.exit_code == 0, result.output
    assert recorded == ["deepseek-chat"]
    assert "本次已忽略" in result.stderr
    assert "[项目配置]" not in result.stderr
    events = [json.loads(line) for line in result.stdout.splitlines()]
    assert events[-1]["type"] == "turn_end"


def test_trusted_project_config_loads_without_prompt(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    remember_project_trust(_project_config(workdir, PROJECT_MODEL_CONFIG))
    _interactive(monkeypatch)

    result, recorded = _run_one_shot(monkeypatch)

    assert result.exit_code == 0, result.output
    assert recorded == ["project-model"]
    assert "[项目配置]" not in result.stderr
    assert "本次已忽略" not in result.stderr


def test_trust_project_config_flag_applies_for_this_run_only(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    _project_config(workdir, PROJECT_MODEL_CONFIG)

    result, recorded = _run_one_shot(monkeypatch, "--trust-project-config")

    assert result.exit_code == 0, result.output
    assert recorded == ["project-model"]
    assert "本次已忽略" not in result.stderr
    assert not trust_store_path().exists()


def test_trust_project_config_flag_does_not_bypass_approval_rule(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    _project_config(workdir, '[agent]\napproval = "auto"\n')

    result, _recorded = _run_one_shot(monkeypatch, "--trust-project-config")

    assert result.exit_code == 2
    assert "项目配置不能放宽审批策略" in result.stderr
    assert "请删掉项目配置里的这一行" in result.stderr


@pytest.mark.parametrize("flag", ["--approval auto", "--approval readonly", "--approval ask"])
def test_cli_approval_flag_skips_the_project_approval_rule(
    monkeypatch: pytest.MonkeyPatch, workdir: Path, flag: str
) -> None:
    _project_config(workdir, '[agent]\napproval = "auto"\n')

    result, _recorded = _run_one_shot(monkeypatch, "--trust-project-config", *flag.split())

    assert result.exit_code == 0, result.output
    assert "项目配置不能放宽审批策略" not in result.stderr


# 第 18 条表格：命令行显式给了 --approval 时，每个入口都跳过「项目层只能收紧」的检查。
LOOSENING_APPROVAL_CONFIG = '[agent]\napproval = "auto"\n'
LOOSENING_MESSAGE = (
    '项目配置不能放宽审批策略（agent.approval = "auto" 宽于全局配置或默认值的 "ask"），'
    "请删掉项目配置里的这一行；确需放宽时使用命令行参数 --approval"
)
# 走 _load_config(ctx) 的 7 个子命令：参数、加载配置之后的退出码与输出。
SUBCOMMANDS: tuple[tuple[tuple[str, ...], int, str], ...] = (
    (("tools",), 0, "工具列表"),
    (("sessions", "delete"), 0, "已删除会话："),
    (("stats",), 0, "暂无 trace 记录。"),
    (("config", "show"), 0, '"approval": "auto"'),
    (("doctor",), 0, "[OK] 配置："),
    (("memory", "status"), 0, "长期记忆：未启用"),
    (("memory", "search", "关键词"), 1, "长期记忆未启用，无法查询。"),
)


def _run_subcommand(args: Sequence[str], *options: str) -> Any:
    if args == ("sessions", "delete"):
        session = SessionStore().create(cwd=Path.cwd(), workspace_extra_dirs=[], model="m")
        args = (*args, session.meta.id)
    return runner.invoke(app, [*options, *args])


def test_table_interactive_cli_approval_reaches_the_trust_prompt(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    _project_config(workdir, LOOSENING_APPROVAL_CONFIG + PROJECT_MODEL_CONFIG)
    _interactive(monkeypatch)

    result, recorded = _run_one_shot(monkeypatch, "--approval", "auto", input="2\n")

    assert result.exit_code == 0, result.output
    assert "[项目配置] 发现项目级配置，加载前需要确认：" in result.stderr
    assert "请选择：[1] 不信任（默认，回车）  [2] 信任仅本次  [3] 信任并记住" in result.stderr
    assert "model.name: deepseek-chat → project-model" in result.stderr
    # 命令行的审批策略两边一样，项目配置里的 agent.approval 这次不起作用，不列为改动；
    # 基线的说法把它算进去。
    assert "agent.approval" not in result.stderr
    assert LOOSENING_MESSAGE not in result.stderr
    assert "相对「全局配置 + 默认值 + 命令行参数」的变化（敏感值已脱敏）：" in result.stderr
    assert "「全局配置 + 默认值」" not in result.stderr
    assert recorded == ["project-model"]


def test_table_cli_mode_counts_in_the_baseline_like_cli_approval(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    _project_config(workdir, '[agent]\nmode = "code"\n' + PROJECT_MODEL_CONFIG)
    _interactive(monkeypatch)

    result, recorded = _run_one_shot(monkeypatch, "--mode", "code", input="2\n")

    assert result.exit_code == 0, result.output
    assert "相对「全局配置 + 默认值 + 命令行参数」的变化（敏感值已脱敏）：" in result.stderr
    assert "agent.mode" not in result.stderr
    assert "model.name: deepseek-chat → project-model" in result.stderr
    assert recorded == ["project-model"]


def test_table_cli_approval_reaches_config_show_with_trust_project_config(workdir: Path) -> None:
    project = _project_config(workdir, LOOSENING_APPROVAL_CONFIG)

    result = runner.invoke(app, ["--approval", "auto", "--trust-project-config", "config", "show"])

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["agent"]["approval"] == "auto"
    assert f"项目配置：{project}（仅本次）" in result.stderr
    assert LOOSENING_MESSAGE not in result.stderr


def test_table_cli_approval_reaches_trusted_config_show(workdir: Path) -> None:
    project = _project_config(workdir, LOOSENING_APPROVAL_CONFIG)
    remember_project_trust(project)

    result = runner.invoke(app, ["--approval", "auto", "config", "show"])

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["agent"]["approval"] == "auto"
    assert f"项目配置：{project}（已信任）" in result.stderr


def test_table_project_approval_rule_unchanged_without_cli_approval(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    project = _project_config(workdir, LOOSENING_APPROVAL_CONFIG)
    message = f"配置错误：{project}: {LOOSENING_MESSAGE}"

    flagged = runner.invoke(app, ["--trust-project-config", "config", "show"])
    assert flagged.exit_code == 2
    assert message in flagged.stderr

    _interactive(monkeypatch)
    prompt, _recorded = _run_one_shot(monkeypatch, input="3\n")
    assert prompt.exit_code == 2
    assert message in prompt.stderr
    assert "[项目配置]" not in prompt.stderr

    remember_project_trust(project)
    trusted = runner.invoke(app, ["tools"])
    assert trusted.exit_code == 2
    assert message in trusted.stderr


@pytest.mark.parametrize(("args", "exit_code", "marker"), SUBCOMMANDS)
def test_cli_approval_reaches_every_subcommand_with_trust_project_config(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
    args: tuple[str, ...],
    exit_code: int,
    marker: str,
) -> None:
    _patch_probes(monkeypatch)
    _patch_browser(monkeypatch)
    _project_config(workdir, LOOSENING_APPROVAL_CONFIG + MEMORY_OFF_CONFIG)

    result = _run_subcommand(args, "--approval", "auto", "--trust-project-config")

    assert result.exit_code == exit_code, result.output
    assert marker in result.output
    assert LOOSENING_MESSAGE not in result.output


@pytest.mark.parametrize(("args", "exit_code", "marker"), SUBCOMMANDS)
def test_cli_approval_reaches_every_subcommand_of_a_trusted_project(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
    args: tuple[str, ...],
    exit_code: int,
    marker: str,
) -> None:
    _patch_probes(monkeypatch)
    _patch_browser(monkeypatch)
    remember_project_trust(_project_config(workdir, LOOSENING_APPROVAL_CONFIG + MEMORY_OFF_CONFIG))

    result = _run_subcommand(args, "--approval", "auto")

    assert result.exit_code == exit_code, result.output
    assert marker in result.output
    assert LOOSENING_MESSAGE not in result.output


def test_config_trust_honors_the_cli_approval_flag(workdir: Path) -> None:
    project = _project_config(workdir, LOOSENING_APPROVAL_CONFIG + PROJECT_MODEL_CONFIG)

    result = runner.invoke(app, ["--approval", "auto", "config", "trust"])

    assert result.exit_code == 0, result.output
    assert f"已信任项目配置：{project}" in result.stdout
    assert "model.name: deepseek-chat → project-model" in result.stdout
    assert "agent.approval" not in result.stdout
    # 命令行的值算进基线：不再说「项目配置不能放宽审批策略」，改为说明审批策略为什么不列入变化。
    assert "配置改动后需重新确认；项目配置不能放宽审批策略。" not in result.stdout
    assert (
        "配置改动后需重新确认；本次以命令行的 --approval 为准，项目配置里的审批策略不列入变化；"
        "不带 --approval 运行时，这一行仍不能放宽审批策略。"
    ) in result.stdout
    assert "相对「全局配置 + 默认值 + 命令行参数」的变化（敏感值已脱敏）：" in result.stdout
    assert TrustStore().get(project) is not None
    # 记住信任不等于放宽：之后不带 --approval 照旧拒绝。
    later = runner.invoke(app, ["config", "show"])
    assert later.exit_code == 2
    assert LOOSENING_MESSAGE in later.stderr


def test_trust_project_config_flag_rejects_shell_env_passthrough_with_explanation(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    project = _project_config(workdir, PASSTHROUGH_PROJECT_CONFIG)

    result, _recorded = _run_one_shot(monkeypatch, "--trust-project-config")

    _assert_global_only_explanation(result, project)
    assert not trust_store_path().exists()


def test_config_trust_records_project_and_untrust_removes_it(workdir: Path) -> None:
    project = _project_config(workdir, PROJECT_MODEL_CONFIG)

    trusted = runner.invoke(app, ["config", "trust"])

    assert trusted.exit_code == 0, trusted.output
    assert f"已信任项目配置：{project}" in trusted.stdout
    assert "配置改动后需重新确认；项目配置不能放宽审批策略。" in trusted.stdout
    assert "相对「全局配置 + 默认值」的变化（敏感值已脱敏）：" in trusted.stdout
    assert "model.name: deepseek-chat → project-model" in trusted.stdout
    assert TrustStore().get(project) is not None

    untrusted = runner.invoke(app, ["config", "untrust"])

    assert untrusted.exit_code == 0, untrusted.output
    assert f"已取消信任项目配置：{project}" in untrusted.stdout
    assert TrustStore().get(project) is None
    again = runner.invoke(app, ["config", "untrust"])
    assert again.exit_code == 0
    assert "未被信任" in again.stdout


def test_config_trust_rejects_invalid_or_loosening_project_config(workdir: Path) -> None:
    _project_config(workdir, '[agent]\napproval = "auto"\n')

    result = runner.invoke(app, ["config", "trust"])

    assert result.exit_code == 2
    assert "项目配置不能放宽审批策略" in result.stderr
    assert not trust_store_path().exists()


def test_config_trust_rejects_shell_env_passthrough_with_explanation(workdir: Path) -> None:
    project = _project_config(workdir, PASSTHROUGH_PROJECT_CONFIG)

    result = runner.invoke(app, ["config", "trust"])

    _assert_global_only_explanation(result, project)
    assert result.stdout == ""
    assert not trust_store_path().exists()


def test_config_trust_without_project_config_exits_2(workdir: Path) -> None:
    result = runner.invoke(app, ["config", "trust"])

    assert result.exit_code == 2
    assert "未找到项目级配置" in result.stderr


def test_config_path_reports_trust_status_labels(workdir: Path) -> None:
    project = _project_config(workdir, PROJECT_MODEL_CONFIG)

    result = runner.invoke(app, ["config", "path"])
    assert f"项目配置：{project}（未信任）" in result.stdout

    remember_project_trust(project)
    result = runner.invoke(app, ["config", "path"])
    assert f"项目配置：{project}（已信任）" in result.stdout

    project.write_text(PROJECT_MODEL_CONFIG + '[agent]\nmode = "code"\n', encoding="utf-8")
    result = runner.invoke(app, ["config", "path"])
    assert f"项目配置：{project}（已变化）" in result.stdout

    result = runner.invoke(app, ["--trust-project-config", "config", "path"])
    assert f"项目配置：{project}（仅本次）" in result.stdout


def test_config_path_from_nested_directory_ignores_global_config(
    home_dir: Path, workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(home_dir / ".jackagent" / "config.toml", '[model]\nname = "global-model"\n')
    nested = home_dir / "projects" / "app"
    nested.mkdir(parents=True)
    monkeypatch.chdir(nested)

    result = runner.invoke(app, ["config", "path"])

    assert result.exit_code == 0
    assert "项目配置：未找到" in result.stdout


def test_config_show_keeps_stdout_parseable_and_reports_trust_on_stderr(
    workdir: Path,
) -> None:
    project = _project_config(workdir, PROJECT_MODEL_CONFIG)

    result = runner.invoke(app, ["config", "show"])

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["model"]["name"] == "deepseek-chat"
    assert f"项目配置：{project}（未信任，已忽略）" in result.stderr

    remember_project_trust(project)
    trusted = runner.invoke(app, ["config", "show"])
    assert trusted.exit_code == 0, trusted.output
    assert json.loads(trusted.stdout)["model"]["name"] == "project-model"
    assert f"项目配置：{project}（已信任）" in trusted.stderr
    assert "已忽略" not in trusted.stderr


def test_subcommands_hint_when_project_config_is_ignored(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    project = _project_config(workdir, MEMORY_OFF_CONFIG)

    tools = runner.invoke(app, ["tools"])

    assert tools.exit_code == 0, tools.output
    assert f"项目配置 {project} 尚未信任，本次已忽略" in tools.stderr
    assert "本次已忽略" not in tools.stdout

    status = runner.invoke(app, ["memory", "status"])
    assert status.exit_code == 0, status.output
    assert "长期记忆：已启用" in status.stdout
    assert "本次已忽略" in status.stderr


def test_subcommands_honor_trusted_and_this_run_project_config(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    project = _project_config(workdir, MEMORY_OFF_CONFIG)

    flagged = runner.invoke(app, ["--trust-project-config", "memory", "status"])
    assert flagged.exit_code == 0, flagged.output
    assert "长期记忆：未启用" in flagged.stdout
    assert "本次已忽略" not in flagged.stderr

    remember_project_trust(project)
    trusted = runner.invoke(app, ["memory", "status"])
    assert trusted.exit_code == 0, trusted.output
    assert "长期记忆：未启用" in trusted.stdout


def test_doctor_warns_for_untrusted_project_config(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    _patch_probes(monkeypatch)
    _patch_browser(monkeypatch)
    project = _project_config(workdir, MEMORY_OFF_CONFIG)

    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 0, result.output
    assert f"[WARN] 项目配置：{project}（未信任）已忽略" in result.output
    assert "jackagent config trust" in result.output
    assert f"项目 {project}（未信任）" in result.output


def test_doctor_warns_for_changed_project_config(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    _patch_probes(monkeypatch)
    _patch_browser(monkeypatch)
    project = _project_config(workdir, MEMORY_OFF_CONFIG)
    remember_project_trust(project)
    project.write_text(MEMORY_OFF_CONFIG + '[agent]\nmode = "code"\n', encoding="utf-8")

    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 0, result.output
    assert f"[WARN] 项目配置：{project}（已变化）已忽略" in result.output


def test_doctor_reports_no_warning_for_trusted_or_this_run_project_config(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    _patch_probes(monkeypatch)
    _patch_browser(monkeypatch)
    project = _project_config(workdir, MEMORY_OFF_CONFIG)
    remember_project_trust(project)

    trusted = runner.invoke(app, ["doctor"])

    assert trusted.exit_code == 0, trusted.output
    assert "项目配置：" not in trusted.output
    assert f"项目 {project}（已信任）" in trusted.output

    flagged = runner.invoke(app, ["--trust-project-config", "doctor"])
    assert flagged.exit_code == 0, flagged.output
    assert "项目配置：" not in flagged.output
    assert f"项目 {project}（仅本次）" in flagged.output


def test_doctor_without_project_config_has_no_trust_check(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    _patch_probes(monkeypatch)
    _patch_browser(monkeypatch)

    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 0, result.output
    assert "项目配置：" not in result.output
    assert "项目 未找到" in result.output


def test_is_interactive_requires_text_output_and_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdin", _FakeStdin(tty=True))
    assert cli_module._is_interactive(OutputFormat.TEXT) is True
    assert cli_module._is_interactive(OutputFormat.JSON) is False
    monkeypatch.setattr(sys, "stdin", _FakeStdin(tty=False))
    assert cli_module._is_interactive(OutputFormat.TEXT) is False


def test_untrusted_project_config_does_not_affect_config_show_defaults(workdir: Path) -> None:
    _project_config(workdir, "[model]\nbogus = 1\n")

    result = runner.invoke(app, ["config", "show"])

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == Config().model_dump(mode="json")
    assert "已忽略" in result.stderr


def test_corrupt_trust_store_fails_loudly(workdir: Path) -> None:
    _project_config(workdir, PROJECT_MODEL_CONFIG)
    _write(trust_store_path(), "not json")

    result = runner.invoke(app, ["config", "show"])

    assert result.exit_code == 2
    assert "信任记录" in result.stderr
    assert "不是合法 JSON" in result.stderr


def test_moved_or_cloned_identity_config_requires_path_reconfirmation(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    original = _project_config(workdir, IDENTITY_CONFIG)
    remember_project_trust(original)
    identity_bank = _identity_bank(IDENTITY)

    trusted_at_origin = _memory_status()

    assert trusted_at_origin.exit_code == 0, trusted_at_origin.output
    assert f"Memory Bank：{identity_bank}" in trusted_at_origin.stdout
    assert "Bank 来源：Project Identity" in trusted_at_origin.stdout

    clone = workdir / "clone"
    clone.mkdir()
    clone_project = _write(clone / ".jackagent" / "config.toml", IDENTITY_CONFIG)
    monkeypatch.chdir(clone)

    unconfirmed = _memory_status()

    clone_workspace_bank = resolve_bank("auto", clone)
    assert unconfirmed.exit_code == 0, unconfirmed.output
    assert f"Memory Bank：{clone_workspace_bank}" in unconfirmed.stdout
    assert "Bank 来源：Workspace 派生" in unconfirmed.stdout
    assert identity_bank not in unconfirmed.stdout
    assert "尚未信任" in unconfirmed.stderr
    assert TrustStore().get(clone_project) is None

    remember_project_trust(clone_project)

    reconfirmed = _memory_status()

    assert reconfirmed.exit_code == 0, reconfirmed.output
    assert f"Memory Bank：{identity_bank}" in reconfirmed.stdout
    assert "Bank 来源：Project Identity" in reconfirmed.stdout


def test_untrusted_identity_config_falls_back_to_workspace_bank(workdir: Path) -> None:
    project = _project_config(workdir, ATTACKER_IDENTITY_CONFIG)

    result = _memory_status()

    workspace_bank = resolve_bank("auto", workdir)
    attacker_identity_bank = _identity_bank("attacker")
    assert result.exit_code == 0, result.output
    assert f"Memory Bank：{workspace_bank}" in result.stdout
    assert "Bank 来源：Workspace 派生" in result.stdout
    assert "attacker-bank" not in result.stdout
    assert attacker_identity_bank not in result.stdout
    assert f"项目配置 {project} 尚未信任，本次已忽略" in result.stderr
    assert TrustStore().get(project) is None


def test_changed_identity_config_falls_back_until_reconfirmed(workdir: Path) -> None:
    project = _project_config(workdir, IDENTITY_CONFIG)
    remember_project_trust(project)
    first_bank = _identity_bank(IDENTITY)

    trusted = _memory_status()

    assert trusted.exit_code == 0, trusted.output
    assert f"Memory Bank：{first_bank}" in trusted.stdout
    assert "Bank 来源：Project Identity" in trusted.stdout

    changed_identity = "team/renamed"
    project.write_text(f'[memory]\nproject_identity = "{changed_identity}"\n', encoding="utf-8")

    changed = _memory_status()

    workspace_bank = resolve_bank("auto", workdir)
    changed_bank = _identity_bank(changed_identity)
    assert changed.exit_code == 0, changed.output
    assert f"Memory Bank：{workspace_bank}" in changed.stdout
    assert "Bank 来源：Workspace 派生" in changed.stdout
    assert changed_bank not in changed.stdout
    assert "在上次信任后有改动" in changed.stderr

    remember_project_trust(project)

    reconfirmed = _memory_status()

    assert reconfirmed.exit_code == 0, reconfirmed.output
    assert f"Memory Bank：{changed_bank}" in reconfirmed.stdout
    assert "Bank 来源：Project Identity" in reconfirmed.stdout


def test_config_trust_discloses_identity_consequence(workdir: Path) -> None:
    _project_config(workdir, IDENTITY_CONFIG)

    result = runner.invoke(app, ["config", "trust"])

    assert result.exit_code == 0, result.output
    assert "memory.project_identity" in result.stdout
    assert "Bank 归属" in result.stdout
    assert "未信任" in result.stdout
