from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, BaseMessage

import jackagent.core.observability as observability_module
from jackagent.config import AgentConfig, Config, MemoryConfig, ObservabilityConfig
from jackagent.core.memory import MemoryService
from jackagent.core.model import ModelError
from jackagent.core.runner import SessionRuntime
from jackagent.core.session import Session, SessionStore
from jackagent.security.policy import ApprovalChoice, ApprovalRequest
from jackagent.tools.ask_user import non_interactive_ask
from tests.unit.fakes import FakeHindsightClient, ScriptedChatModel

MEMORY_OFF = MemoryConfig(auto_recall=False, auto_retain=False)


def _trace_path(home_dir: Path, session_id: str) -> Path:
    return home_dir / ".jackagent" / "traces" / f"{session_id}.jsonl"


def _read_records(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _spans(records: list[dict[str, Any]], span: str) -> list[dict[str, Any]]:
    return [record for record in records if record.get("span") == span]


def _single(records: list[dict[str, Any]], span: str) -> dict[str, Any]:
    matches = _spans(records, span)
    assert len(matches) == 1
    return matches[0]


def _make_runtime(
    workdir: Path,
    fake: ScriptedChatModel,
    *,
    config: Config | None = None,
    memory: MemoryService | None = None,
    model_name: str = "deepseek-chat",
    approve: Callable[[ApprovalRequest], ApprovalChoice] | None = None,
) -> tuple[SessionRuntime, Session]:
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model=model_name)
    runtime = SessionRuntime(
        config=Config() if config is None else config,
        session=session,
        model_name=model_name,
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=memory,
        approve=approve,
    )
    return runtime, session


def _read_file_call(call_id: str = "call_1") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "read_file",
                "args": {"file_path": "README.md"},
                "id": call_id,
                "type": "tool_call",
            }
        ],
    )


def _write_file_call(call_id: str, file_path: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "write_file",
                "args": {"file_path": file_path, "content": "hi"},
                "id": call_id,
                "type": "tool_call",
            }
        ],
    )


def _append_turns(session: Session, count: int, *, last_usage: dict[str, int] | None) -> None:
    for index in range(1, count + 1):
        session.append_user_message(f"第{index}轮问题")
        usage = last_usage if index == count else None
        session.append_assistant_message(f"第{index}轮回答", usage)


def test_turn_trace_records_session_turn_model_call_and_tool_call(
    home_dir: Path, workdir: Path
) -> None:
    (workdir / "README.md").write_text("hello world\n", encoding="utf-8")
    fake = ScriptedChatModel(
        script=[
            _read_file_call(),
            AIMessage(
                content="总结：hello world",
                usage_metadata={"input_tokens": 10, "output_tokens": 4, "total_tokens": 14},
            ),
        ]
    )
    runtime, session = _make_runtime(workdir, fake)

    list(runtime.run_turn("读一下 README 并总结"))

    records = _read_records(_trace_path(home_dir, session.meta.id))
    session_span = _single(records, "session")
    assert session_span["model"] == "deepseek-chat"
    assert session_span["mode"] == "auto"
    assert session_span["approval_policy"] == "ask"
    assert "memory_bank" not in session_span
    assert "turn" not in session_span

    turn_span = _single(records, "turn")
    assert turn_span["turn"] == 1
    assert turn_span["model"] == "deepseek-chat"
    assert turn_span["mode"] == "auto"
    assert turn_span["approval_policy"] == "ask"
    assert turn_span["ok"] is True
    assert isinstance(turn_span["duration_ms"], int)
    assert turn_span["duration_ms"] >= 0
    assert turn_span["input_tokens"] == 10
    assert turn_span["output_tokens"] == 4

    model_calls = _spans(records, "model_call")
    assert len(model_calls) == 2
    assert all(call["model"] == "deepseek-chat" for call in model_calls)
    assert all(call["ok"] is True for call in model_calls)
    assert all(isinstance(call["duration_ms"], int) for call in model_calls)
    assert "input_tokens" not in model_calls[0]
    assert model_calls[1]["input_tokens"] == 10
    assert model_calls[1]["output_tokens"] == 4
    assert model_calls[1]["total_tokens"] == 14

    tool_span = _single(records, "tool_call")
    assert tool_span["name"] == "read_file"
    assert tool_span["group"] == "fs"
    assert tool_span["risk"] == "readonly"
    assert tool_span["decision"] == "allow"
    assert tool_span["ok"] is True
    assert isinstance(tool_span["duration_ms"], int)
    assert tool_span["duration_ms"] >= 0
    assert tool_span["args"] == {"file_path": "README.md"}
    assert "hello world" in tool_span["output"]
    assert tool_span["args_chars"] == len(
        json.dumps({"file_path": "README.md"}, ensure_ascii=False, sort_keys=True)
    )
    assert tool_span["output_chars"] == len(tool_span["output"])


def test_trace_redacts_secret_file_content(home_dir: Path, workdir: Path) -> None:
    (workdir / "README.md").write_text("my key is sk-1234567890abcdef\n", encoding="utf-8")
    fake = ScriptedChatModel(script=[_read_file_call(), AIMessage(content="读完了")])
    runtime, session = _make_runtime(workdir, fake)

    list(runtime.run_turn("读 README"))

    path = _trace_path(home_dir, session.meta.id)
    raw = path.read_text(encoding="utf-8")
    assert "sk-1234567890abcdef" not in raw
    assert "***" in raw
    tool_span = _single(_read_records(path), "tool_call")
    assert "***" in tool_span["output"]


def test_capture_tool_io_false_keeps_only_metadata(home_dir: Path, workdir: Path) -> None:
    (workdir / "README.md").write_text("SECRET_BODY_MARKER\n", encoding="utf-8")
    config = Config(observability=ObservabilityConfig(capture_tool_io=False))
    fake = ScriptedChatModel(script=[_read_file_call(), AIMessage(content="读完了")])
    runtime, session = _make_runtime(workdir, fake, config=config)

    list(runtime.run_turn("读 README"))

    path = _trace_path(home_dir, session.meta.id)
    raw = path.read_text(encoding="utf-8")
    assert "README.md" not in raw
    assert "SECRET_BODY_MARKER" not in raw
    tool_span = _single(_read_records(path), "tool_call")
    assert "args" not in tool_span
    assert "output" not in tool_span
    assert tool_span["args_chars"] > 0
    assert tool_span["output_chars"] > 0


def test_approval_allow_records_approval_and_tool_decision(home_dir: Path, workdir: Path) -> None:
    asked: list[ApprovalRequest] = []

    def approve(request: ApprovalRequest) -> ApprovalChoice:
        asked.append(request)
        return ApprovalChoice.ALLOW

    config = Config(agent=AgentConfig(approval="ask"), memory=MEMORY_OFF)
    fake = ScriptedChatModel(
        script=[_write_file_call("call_w", "out.txt"), AIMessage(content="已写入")]
    )
    runtime, session = _make_runtime(
        workdir, fake, config=config, model_name="m", approve=approve
    )

    list(runtime.run_turn("写文件"))

    assert len(asked) == 1
    records = _read_records(_trace_path(home_dir, session.meta.id))
    approval = _single(records, "approval")
    assert approval["name"] == "write_file"
    assert approval["call_id"] == "call_w"
    assert approval["risk"] == "write"
    assert approval["decision"] == "allow"
    assert approval["ok"] is True
    assert isinstance(approval["duration_ms"], int)
    assert approval["duration_ms"] >= 0
    tool_span = _single(records, "tool_call")
    assert tool_span["decision"] == "allow"
    assert tool_span["ok"] is True


def test_approval_remember_records_remember_decision_once(home_dir: Path, workdir: Path) -> None:
    asked: list[ApprovalRequest] = []

    def approve(request: ApprovalRequest) -> ApprovalChoice:
        asked.append(request)
        return ApprovalChoice.REMEMBER

    config = Config(agent=AgentConfig(approval="ask"), memory=MEMORY_OFF)
    fake = ScriptedChatModel(
        script=[
            _write_file_call("call_a", "a.txt"),
            _write_file_call("call_b", "b.txt"),
            AIMessage(content="完成"),
        ]
    )
    runtime, session = _make_runtime(
        workdir, fake, config=config, model_name="m", approve=approve
    )

    list(runtime.run_turn("写两个文件"))

    assert len(asked) == 1
    records = _read_records(_trace_path(home_dir, session.meta.id))
    approval = _single(records, "approval")
    assert approval["decision"] == "remember"
    assert approval["ok"] is True
    tool_spans = _spans(records, "tool_call")
    assert [span["decision"] for span in tool_spans] == ["remember", "allow"]
    assert all(span["ok"] is True for span in tool_spans)


def test_approval_deny_records_denied_approval_and_tool_call(home_dir: Path, workdir: Path) -> None:
    config = Config(agent=AgentConfig(approval="ask"), memory=MEMORY_OFF)
    fake = ScriptedChatModel(
        script=[_write_file_call("call_w", "out.txt"), AIMessage(content="已放弃")]
    )
    runtime, session = _make_runtime(
        workdir,
        fake,
        config=config,
        model_name="m",
        approve=lambda request: ApprovalChoice.DENY,
    )

    list(runtime.run_turn("写文件"))

    records = _read_records(_trace_path(home_dir, session.meta.id))
    approval = _single(records, "approval")
    assert approval["decision"] == "deny"
    assert approval["ok"] is False
    tool_span = _single(records, "tool_call")
    assert tool_span["decision"] == "deny"
    assert tool_span["ok"] is False


def test_memory_recall_and_retain_spans_include_bank_and_metrics(
    home_dir: Path, workdir: Path
) -> None:
    client = FakeHindsightClient()
    client.results = ["用户偏好 Python"]
    memory_config = MemoryConfig()
    service = MemoryService(memory_config, workdir, client=client, warn=lambda _: None)
    config = Config(memory=memory_config)
    fake = ScriptedChatModel(script=[AIMessage(content="你偏好 Python")])
    runtime, session = _make_runtime(workdir, fake, config=config, memory=service)

    list(runtime.run_turn("我的偏好？"))

    records = _read_records(_trace_path(home_dir, session.meta.id))
    assert _single(records, "session")["memory_bank"] == service.bank_id
    assert _single(records, "turn")["memory_bank"] == service.bank_id
    memory_spans = _spans(records, "memory")
    assert [span["name"] for span in memory_spans] == ["recall", "retain"]
    recall_span, retain_span = memory_spans
    assert recall_span["bank"] == service.bank_id
    assert recall_span["hits"] == 1
    assert recall_span["injected_chars"] > 0
    assert recall_span["ok"] is True
    assert isinstance(recall_span["duration_ms"], int)
    assert retain_span["bank"] == service.bank_id
    assert retain_span["chars"] > 0
    assert retain_span["operation_id"] == "op-1"
    assert retain_span["ok"] is True
    assert isinstance(retain_span["duration_ms"], int)


def test_memory_failure_spans_mark_ok_false(home_dir: Path, workdir: Path) -> None:
    client = FakeHindsightClient()
    client.fail_recall = RuntimeError("hindsight down")
    client.fail_retain = RuntimeError("hindsight down")
    memory_config = MemoryConfig()
    service = MemoryService(memory_config, workdir, client=client, warn=lambda _: None)
    config = Config(memory=memory_config)
    fake = ScriptedChatModel(script=[AIMessage(content="回答")])
    runtime, session = _make_runtime(workdir, fake, config=config, memory=service)

    list(runtime.run_turn("你好"))

    records = _read_records(_trace_path(home_dir, session.meta.id))
    memory_spans = _spans(records, "memory")
    assert [span["name"] for span in memory_spans] == ["recall", "retain"]
    assert all(span["ok"] is False for span in memory_spans)
    assert all(span["bank"] == service.bank_id for span in memory_spans)


def test_manual_compaction_records_compaction_span_and_model_call(
    home_dir: Path, workdir: Path
) -> None:
    fake = ScriptedChatModel(script=[AIMessage(content="摘要内容")])
    runtime, session = _make_runtime(workdir, fake, model_name="m")
    _append_turns(session, 7, last_usage=None)

    result = runtime.compact()

    assert result is not None
    records = _read_records(_trace_path(home_dir, session.meta.id))
    compaction = _single(records, "compaction")
    assert compaction["trigger"] == "manual"
    assert compaction["replaced_count"] == 2
    assert compaction["replaced_until"] == session.records[1].ts
    assert compaction["summary_chars"] == len(result.content)
    assert compaction["ok"] is True
    assert isinstance(compaction["duration_ms"], int)
    model_call = _single(records, "model_call")
    assert model_call["model"] == "m"
    assert model_call["ok"] is True


def test_auto_compaction_records_auto_trigger(home_dir: Path, workdir: Path) -> None:
    config = Config.model_validate({"model": {"context_window": 100}})
    fake = ScriptedChatModel(
        script=[AIMessage(content="自动摘要"), AIMessage(content="第八轮回答")]
    )
    runtime, session = _make_runtime(workdir, fake, config=config, model_name="m")
    _append_turns(session, 7, last_usage={"input": 60, "output": 10})

    list(runtime.run_turn("第8轮问题"))

    records = _read_records(_trace_path(home_dir, session.meta.id))
    compaction = _single(records, "compaction")
    assert compaction["trigger"] == "auto"
    assert compaction["ok"] is True
    assert compaction["replaced_count"] == 4
    assert len(_spans(records, "model_call")) == 2
    assert _single(records, "turn")["ok"] is True


def test_model_failure_records_failed_turn_and_model_call(
    home_dir: Path, workdir: Path
) -> None:
    fake = ScriptedChatModel(script=[], fail_with="auth")
    runtime, session = _make_runtime(workdir, fake)

    with pytest.raises(ModelError):
        list(runtime.run_turn("你好"))

    records = _read_records(_trace_path(home_dir, session.meta.id))
    turn_span = _single(records, "turn")
    assert turn_span["ok"] is False
    assert turn_span["error_code"] == "auth"
    model_call = _single(records, "model_call")
    assert model_call["ok"] is False
    assert "invalid api key" in model_call["error"]


def test_trace_write_failure_warns_once_and_turn_completes(
    home_dir: Path, workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blocked = workdir / "blocked-trace"
    blocked.write_text("not a directory", encoding="utf-8")
    config = Config(observability=ObservabilityConfig(trace_dir=str(blocked)))
    fake = ScriptedChatModel(script=[AIMessage(content="回答")])
    runtime, _session = _make_runtime(workdir, fake, config=config)

    events = list(runtime.run_turn("你好"))

    assert events[-1].type == "turn_end"
    captured = capsys.readouterr()
    assert "警告：trace 写入失败" in captured.err
    assert "不影响对话" in captured.err
    assert captured.err.count("trace 写入失败") == 1


def test_switch_session_binds_new_trace_file(home_dir: Path, workdir: Path) -> None:
    fake = ScriptedChatModel(script=[AIMessage(content="A 回答"), AIMessage(content="B 回答")])
    runtime, session_a = _make_runtime(workdir, fake)
    list(runtime.run_turn("A 问题"))

    session_b = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="deepseek-chat")
    runtime.switch_session(session_b)
    list(runtime.run_turn("B 问题"))

    path_a = _trace_path(home_dir, session_a.meta.id)
    path_b = _trace_path(home_dir, session_b.meta.id)
    assert path_a.is_file()
    assert path_b.is_file()
    records_a = _read_records(path_a)
    records_b = _read_records(path_b)
    assert all(record["session_id"] == session_a.meta.id for record in records_a)
    assert all(record["session_id"] == session_b.meta.id for record in records_b)
    assert records_a[0]["trace_id"] != records_b[0]["trace_id"]
    assert _single(records_b, "session")["model"] == "deepseek-chat"
    assert _single(records_b, "turn")["turn"] == 1


class _FakeLangfuseClient:
    def __init__(self) -> None:
        self.shutdown_calls = 0

    def auth_check(self) -> bool:
        return True

    def shutdown(self) -> None:
        self.shutdown_calls += 1


class _RecordingCallbackHandler(BaseCallbackHandler):
    def __init__(self) -> None:
        self.metadata_entries: list[dict[str, Any]] = []

    def on_chain_start(
        self,
        serialized: dict[str, Any],
        inputs: dict[str, Any],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        self._record(metadata)

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        self._record(metadata)

    def _record(self, metadata: Mapping[str, Any] | None) -> None:
        if isinstance(metadata, Mapping):
            self.metadata_entries.append(dict(metadata))


def _set_langfuse_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-langfuse-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-langfuse-test")
    monkeypatch.setenv("LANGFUSE_BASE_URL", "http://langfuse.test")


def _patch_langfuse_factories(
    monkeypatch: pytest.MonkeyPatch,
    *,
    client: Any,
    handler: Any,
) -> None:
    def create_client(**kwargs: Any) -> Any:
        return client

    def create_handler(*, public_key: str) -> Any:
        return handler

    monkeypatch.setattr(observability_module, "_create_langfuse_client", create_client)
    monkeypatch.setattr(observability_module, "_create_langfuse_handler", create_handler)


def test_langfuse_provider_reports_metadata_and_keeps_local_trace(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    _set_langfuse_env(monkeypatch)
    langfuse_client = _FakeLangfuseClient()
    handler = _RecordingCallbackHandler()
    _patch_langfuse_factories(monkeypatch, client=langfuse_client, handler=handler)
    memory_config = MemoryConfig()
    service = MemoryService(
        memory_config, workdir, client=FakeHindsightClient(), warn=lambda _: None
    )
    config = Config(
        observability=ObservabilityConfig(provider="langfuse"),
        memory=memory_config,
    )
    fake = ScriptedChatModel(script=[AIMessage(content="回答")])
    runtime, session = _make_runtime(workdir, fake, config=config, memory=service)

    events = list(runtime.run_turn("你好"))
    runtime.close()

    assert events[-1].type == "turn_end"
    path = _trace_path(home_dir, session.meta.id)
    assert path.is_file()
    assert _single(_read_records(path), "turn")["ok"] is True
    expected = {
        "langfuse_session_id": session.meta.id,
        "model": "deepseek-chat",
        "mode": "auto",
        "approval_policy": "ask",
        "memory_bank": service.bank_id,
    }
    assert handler.metadata_entries
    assert any(expected.items() <= entry.items() for entry in handler.metadata_entries)
    assert langfuse_client.shutdown_calls == 1


def test_langfuse_provider_passes_metadata_to_compaction_model_calls(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    _set_langfuse_env(monkeypatch)
    langfuse_client = _FakeLangfuseClient()
    handler = _RecordingCallbackHandler()
    _patch_langfuse_factories(monkeypatch, client=langfuse_client, handler=handler)
    memory_config = MemoryConfig()
    service = MemoryService(
        memory_config, workdir, client=FakeHindsightClient(), warn=lambda _: None
    )
    config = Config(
        observability=ObservabilityConfig(provider="langfuse"),
        memory=memory_config,
    )
    fake = ScriptedChatModel(script=[AIMessage(content="摘要内容")])
    runtime, session = _make_runtime(
        workdir, fake, config=config, memory=service, model_name="custom-model"
    )
    _append_turns(session, 7, last_usage=None)
    handler.metadata_entries.clear()

    result = runtime.compact()
    runtime.close()

    assert result is not None
    expected = {
        "langfuse_session_id": session.meta.id,
        "model": "custom-model",
        "mode": "auto",
        "approval_policy": "ask",
        "memory_bank": service.bank_id,
    }
    assert handler.metadata_entries
    assert any(expected.items() <= entry.items() for entry in handler.metadata_entries)
    assert langfuse_client.shutdown_calls == 1


def test_langfuse_init_failure_warns_once_and_turn_keeps_local_trace(
    monkeypatch: pytest.MonkeyPatch,
    home_dir: Path,
    workdir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _set_langfuse_env(monkeypatch)

    def missing(**kwargs: Any) -> Any:
        raise ImportError("No module named 'langfuse'")

    monkeypatch.setattr(observability_module, "_create_langfuse_client", missing)
    config = Config(observability=ObservabilityConfig(provider="langfuse"))
    fake = ScriptedChatModel(script=[AIMessage(content="回答")])
    runtime, session = _make_runtime(workdir, fake, config=config)

    events = list(runtime.run_turn("你好"))
    runtime.close()

    assert events[-1].type == "turn_end"
    captured = capsys.readouterr()
    assert "警告：Langfuse 上报不可用" in captured.err
    assert "已降级到本地 trace，不影响对话" in captured.err
    assert captured.err.count("Langfuse 上报不可用") == 1
    path = _trace_path(home_dir, session.meta.id)
    assert path.is_file()
    assert _single(_read_records(path), "turn")["ok"] is True


def test_langfuse_provider_with_trace_disabled_creates_no_client(
    monkeypatch: pytest.MonkeyPatch, home_dir: Path, workdir: Path
) -> None:
    _set_langfuse_env(monkeypatch)

    def fail(**kwargs: Any) -> Any:
        raise AssertionError("trace disabled must not create a langfuse client")

    monkeypatch.setattr(observability_module, "_create_langfuse_client", fail)
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="deepseek-chat")
    fake = ScriptedChatModel(script=[AIMessage(content="回答")])
    runtime = SessionRuntime(
        config=Config(observability=ObservabilityConfig(provider="langfuse")),
        session=session,
        model_name="deepseek-chat",
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=None,
        trace_enabled=False,
    )

    events = list(runtime.run_turn("你好"))
    runtime.close()

    assert events[-1].type == "turn_end"
    assert not _trace_path(home_dir, session.meta.id).exists()


def test_runtime_close_shuts_down_langfuse_client(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    _set_langfuse_env(monkeypatch)
    langfuse_client = _FakeLangfuseClient()
    handler = _RecordingCallbackHandler()
    _patch_langfuse_factories(monkeypatch, client=langfuse_client, handler=handler)
    config = Config(observability=ObservabilityConfig(provider="langfuse"))
    fake = ScriptedChatModel(script=[])
    runtime, _session = _make_runtime(workdir, fake, config=config)

    assert langfuse_client.shutdown_calls == 0
    runtime.close()
    assert langfuse_client.shutdown_calls == 1
