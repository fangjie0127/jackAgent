from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any, cast

import httpx
import openai
import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from langchain_core.outputs import ChatGenerationChunk
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from jackagent.config import ConfigError, ModelConfig
from jackagent.core import model as model_module
from jackagent.core.model import (
    ModelError,
    build_chat_model,
    classify_model_error,
    probe_connectivity,
    probe_tool_calling,
    retry_rate_limited,
)
from tests.unit.fakes import ScriptedChatModel, make_openai_error


def make_litellm_rate_limit_error() -> Exception:
    error_cls: type[Exception] = type(
        "RateLimitError", (Exception,), {"__module__": "litellm.exceptions"}
    )
    return error_cls("rate limit")


def make_provider_error(
    name: str,
    module: str,
    *,
    status_code: int | None = None,
) -> Exception:
    attrs: dict[str, Any] = {"__module__": module}
    if status_code is not None:
        attrs["status_code"] = status_code
    error_cls: type[Exception] = type(name, (Exception,), attrs)
    return error_cls(f"{name} from {module}")


class FakeProviderChat:
    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.bind_calls: list[tuple[Any, dict[str, Any]]] = []
        self.attempts = 0

    def bind_tools(self, tools: Any, **kwargs: Any) -> Runnable[Any, str]:
        self.bind_calls.append((tools, dict(kwargs)))

        def call(messages: Any) -> str:
            self.attempts += 1
            if self.attempts < 2:
                raise make_provider_error(
                    "RateLimitError", "anthropic._exceptions", status_code=429
                )
            return "ok"

        return RunnableLambda(call)


class FakeChatLiteLLM:
    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.bind_calls: list[tuple[Any, dict[str, Any]]] = []
        self.attempts = 0

    def bind_tools(self, tools: Any, **kwargs: Any) -> Runnable[Any, str]:
        self.bind_calls.append((tools, dict(kwargs)))

        def call(messages: Any) -> str:
            self.attempts += 1
            if self.attempts < 3:
                raise make_litellm_rate_limit_error()
            return "ok"

        return RunnableLambda(call)


def test_classify_auth_errors_mentions_env_var() -> None:
    auth = classify_model_error(make_openai_error("auth"), "JACKAGENT_API_KEY")
    assert auth.code == "auth"
    assert "JACKAGENT_API_KEY" in auth.message
    permission = classify_model_error(make_openai_error("permission"), "MY_KEY")
    assert permission.code == "auth"
    assert "MY_KEY" in permission.message


def test_classify_rate_limit_mentions_retries() -> None:
    error = classify_model_error(make_openai_error("rate_limit"), "K")
    assert error.code == "rate_limit"
    assert "3 次" in error.message


def test_classify_litellm_rate_limit_mentions_retries() -> None:
    error = classify_model_error(make_litellm_rate_limit_error(), "K")
    assert error.code == "rate_limit"
    assert "3 次" in error.message


def test_classify_context_length() -> None:
    error = classify_model_error(make_openai_error("context_length"), "K")
    assert error.code == "context_length"
    assert "上下文" in error.message
    wrapped = classify_model_error(RuntimeError("input exceeds the context window"), "K")
    assert wrapped.code == "context_length"


def test_classify_network_errors() -> None:
    assert classify_model_error(make_openai_error("network"), "K").code == "network"
    assert classify_model_error(httpx.ConnectError("boom"), "K").code == "network"
    assert classify_model_error(TimeoutError("slow"), "K").code == "network"


def test_classify_walks_exception_chain() -> None:
    try:
        try:
            raise make_openai_error("auth")
        except Exception as inner:
            raise RuntimeError("wrapper") from inner
    except RuntimeError as outer:
        error = classify_model_error(outer, "ENV_KEY")
    assert error.code == "auth"
    assert "ENV_KEY" in error.message


def test_classify_unknown_and_passthrough() -> None:
    unknown = classify_model_error(ValueError("boom"), "K")
    assert unknown.code == "unknown"
    assert "boom" in unknown.message
    existing = ModelError("network", "网络错误")
    assert classify_model_error(existing, "K") is existing


def test_retry_rate_limited_succeeds_within_attempts() -> None:
    attempts = 0

    def flaky(value: str) -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise make_openai_error("rate_limit")
        return f"ok:{value}"

    result = retry_rate_limited(RunnableLambda(flaky), initial_delay_s=0.0).invoke("x")
    assert result == "ok:x"
    assert attempts == 3


def test_retry_rate_limited_stops_after_four_attempts() -> None:
    attempts = 0

    def always_fail(value: str) -> str:
        nonlocal attempts
        attempts += 1
        raise make_openai_error("rate_limit")

    with pytest.raises(openai.RateLimitError):
        retry_rate_limited(RunnableLambda(always_fail), initial_delay_s=0.0).invoke("x")
    assert attempts == 4


def test_retry_rate_limited_does_not_retry_other_errors() -> None:
    attempts = 0

    def value_error(value: str) -> str:
        nonlocal attempts
        attempts += 1
        raise ValueError("bad")

    with pytest.raises(ValueError):
        retry_rate_limited(RunnableLambda(value_error), initial_delay_s=0.0).invoke("x")
    assert attempts == 1


def test_retry_rate_limited_retries_litellm_rate_limit() -> None:
    attempts = 0

    def flaky(value: str) -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise make_litellm_rate_limit_error()
        return f"ok:{value}"

    result = retry_rate_limited(RunnableLambda(flaky), initial_delay_s=0.0).invoke("x")
    assert result == "ok:x"
    assert attempts == 3


def test_retry_rate_limited_litellm_stops_after_four_attempts() -> None:
    attempts = 0

    def always_fail(value: str) -> str:
        nonlocal attempts
        attempts += 1
        raise make_litellm_rate_limit_error()

    with pytest.raises(Exception, match="rate limit"):
        retry_rate_limited(RunnableLambda(always_fail), initial_delay_s=0.0).invoke("x")
    assert attempts == 4


def test_build_chat_model_openai_uses_config_and_model_name() -> None:
    model_config = ModelConfig(
        name="deepseek-chat",
        base_url="https://api.deepseek.com",
        temperature=0.3,
        max_output_tokens=1024,
    )
    model = build_chat_model(model_config, "sk-test", "custom-model")
    assert isinstance(model, ChatOpenAI)
    assert model.model_name == "custom-model"
    assert model.openai_api_base == "https://api.deepseek.com"
    assert isinstance(model.openai_api_key, SecretStr)
    assert model.openai_api_key.get_secret_value() == "sk-test"
    assert model.temperature == 0.3
    assert model.max_tokens == 1024
    assert model.max_retries == 0
    assert model.streaming is True
    assert model.stream_usage is True
    assert model._get_ls_params().get("ls_provider") == "openai"
    assert model._get_ls_params().get("ls_model_name") == "custom-model"


def test_built_openai_model_retries_rate_limit_when_invoking_bound_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(model_module, "RATE_LIMIT_INITIAL_DELAY_S", 0.0)
    attempts = 0

    def fake_stream(
        self: ChatOpenAI,
        messages: object,
        stop: list[str] | None = None,
        run_manager: object = None,
        **kwargs: object,
    ) -> Iterator[ChatGenerationChunk]:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise make_openai_error("rate_limit")
        yield ChatGenerationChunk(message=AIMessageChunk(content="ok"))

    monkeypatch.setattr(ChatOpenAI, "_stream", fake_stream)
    model = build_chat_model(ModelConfig(), "sk-test", "deepseek-chat")
    bound = model.bind_tools([])
    result = bound.invoke([HumanMessage(content="hi")])
    assert attempts == 3
    assert isinstance(result, AIMessage)
    assert result.content == "ok"


def test_build_chat_model_litellm_missing_dependency(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_import(name: str) -> object:
        raise ImportError(name)

    monkeypatch.setattr(model_module, "import_module", fake_import)
    with pytest.raises(ConfigError, match="langchain-litellm"):
        build_chat_model(ModelConfig(provider="litellm"), "key", "deepseek/deepseek-chat")


def test_built_litellm_model_retries_rate_limit_when_invoking_bound_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(model_module, "RATE_LIMIT_INITIAL_DELAY_S", 0.0)
    fake_module = SimpleNamespace(ChatLiteLLM=FakeChatLiteLLM)
    monkeypatch.setattr(model_module, "import_module", lambda name: fake_module)
    model_config = ModelConfig(
        provider="litellm",
        base_url="https://litellm.example.com",
        temperature=0.3,
        max_output_tokens=1024,
    )
    model = build_chat_model(model_config, "key", "deepseek/deepseek-chat")
    fake_model = cast(FakeChatLiteLLM, model)
    assert fake_model.kwargs == {
        "model": "deepseek/deepseek-chat",
        "api_key": "key",
        "temperature": 0.3,
        "max_tokens": 1024,
        "api_base": "https://litellm.example.com",
    }
    result = model.bind_tools([], parallel_tool_calls=False).invoke([HumanMessage(content="hi")])
    assert result == "ok"
    assert fake_model.bind_calls == [([], {"parallel_tool_calls": False})]
    assert fake_model.attempts == 3


def test_probe_connectivity_passes_with_scripted_model() -> None:
    model = ScriptedChatModel(script=[AIMessage(content="OK")])
    probe_connectivity(model, "JACKAGENT_API_KEY")
    assert len(model.seen_messages) == 1
    assert isinstance(model.seen_messages[0][0], HumanMessage)


def test_probe_connectivity_maps_auth_error() -> None:
    model = ScriptedChatModel(script=[], fail_with="auth")
    with pytest.raises(ModelError) as exc_info:
        probe_connectivity(model, "JACKAGENT_API_KEY")
    assert exc_info.value.code == "auth"
    assert "JACKAGENT_API_KEY" in exc_info.value.message


def test_probe_tool_calling_passes_when_model_returns_tool_call() -> None:
    model = ScriptedChatModel(
        script=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "probe_ping",
                        "args": {"text": "pong"},
                        "id": "call_1",
                        "type": "tool_call",
                    }
                ],
            )
        ]
    )
    probe_tool_calling(model, "JACKAGENT_API_KEY")
    assert model.bound_tool_names == [["probe_ping"]]


def test_probe_tool_calling_fails_without_tool_call() -> None:
    model = ScriptedChatModel(script=[AIMessage(content="不支持工具调用")])
    with pytest.raises(ModelError) as exc_info:
        probe_tool_calling(model, "JACKAGENT_API_KEY")
    assert exc_info.value.code == "tool_calling"
    assert "工具调用" in exc_info.value.message


def test_build_chat_model_anthropic_uses_native_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(model_module, "RATE_LIMIT_INITIAL_DELAY_S", 0.0)
    fake_module = SimpleNamespace(ChatAnthropic=FakeProviderChat)
    monkeypatch.setattr(model_module, "import_module", lambda name: fake_module)
    model_config = ModelConfig(provider="anthropic", temperature=0.3, max_output_tokens=1024)

    model = build_chat_model(model_config, "key", "claude-custom")
    fake_model = cast(FakeProviderChat, model)

    assert fake_model.kwargs["model"] == "claude-custom"
    assert isinstance(fake_model.kwargs["api_key"], SecretStr)
    assert fake_model.kwargs["api_key"].get_secret_value() == "key"
    assert fake_model.kwargs["temperature"] == 0.3
    assert fake_model.kwargs["max_tokens"] == 1024
    assert fake_model.kwargs["max_retries"] == 0
    assert fake_model.kwargs["streaming"] is True
    assert fake_model.kwargs["stream_usage"] is True
    assert "base_url" not in fake_model.kwargs

    result = model.bind_tools([], parallel_tool_calls=False).invoke([HumanMessage(content="hi")])
    assert result == "ok"
    assert fake_model.attempts == 2


def test_build_chat_model_gemini_uses_native_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(model_module, "RATE_LIMIT_INITIAL_DELAY_S", 0.0)
    fake_module = SimpleNamespace(ChatGoogleGenerativeAI=FakeProviderChat)
    monkeypatch.setattr(model_module, "import_module", lambda name: fake_module)
    model_config = ModelConfig(
        provider="gemini",
        base_url="https://generativelanguage.googleapis.com",
        temperature=0.3,
        max_output_tokens=1024,
    )

    model = build_chat_model(model_config, "key", "gemini-custom")
    fake_model = cast(FakeProviderChat, model)

    assert fake_model.kwargs["model"] == "gemini-custom"
    assert fake_model.kwargs["api_key"].get_secret_value() == "key"
    assert fake_model.kwargs["temperature"] == 0.3
    assert fake_model.kwargs["max_tokens"] == 1024
    assert fake_model.kwargs["streaming"] is True
    assert fake_model.kwargs["base_url"] == "https://generativelanguage.googleapis.com"


def test_build_chat_model_openai_uses_placeholder_for_empty_key() -> None:
    model = build_chat_model(ModelConfig(provider="ollama"), "", "llama3.1")
    assert isinstance(model, ChatOpenAI)
    assert isinstance(model.openai_api_key, SecretStr)
    assert model.openai_api_key.get_secret_value() == "not-needed"
    assert model.openai_api_base == "http://localhost:11434/v1"


def test_build_chat_model_litellm_omits_empty_key(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_module = SimpleNamespace(ChatLiteLLM=FakeProviderChat)
    monkeypatch.setattr(model_module, "import_module", lambda name: fake_module)
    model = build_chat_model(
        ModelConfig(provider="litellm", temperature=0.3, max_output_tokens=1024),
        "",
        "openai/gpt-4o-mini",
    )
    fake_model = cast(FakeProviderChat, model)
    assert fake_model.kwargs == {
        "model": "openai/gpt-4o-mini",
        "temperature": 0.3,
        "max_tokens": 1024,
    }


def test_classify_provider_auth_and_rate_limit_errors() -> None:
    anthropic_auth = make_provider_error(
        "AuthenticationError", "anthropic._exceptions", status_code=401
    )
    assert classify_model_error(anthropic_auth, "ANTHROPIC_API_KEY").code == "auth"
    google_auth = make_provider_error("Unauthorized", "google.api_core.exceptions", status_code=403)
    assert classify_model_error(google_auth, "GEMINI_API_KEY").code == "auth"
    google_rate = make_provider_error(
        "ResourceExhausted", "google.api_core.exceptions", status_code=429
    )
    assert classify_model_error(google_rate, "GEMINI_API_KEY").code == "rate_limit"
    anthropic_rate = make_provider_error("RateLimitError", "anthropic._exceptions", status_code=429)
    assert classify_model_error(anthropic_rate, "ANTHROPIC_API_KEY").code == "rate_limit"


def test_classify_auth_without_env_var() -> None:
    error = classify_model_error(
        make_provider_error("AuthenticationError", "anthropic._exceptions"),
        "",
    )
    assert error.code == "auth"
    assert "API Key 配置" in error.message


def test_retry_rate_limited_covers_provider_rate_limit_errors() -> None:
    attempts = 0

    def flaky(value: str) -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise make_provider_error(
                "ResourceExhausted", "google.api_core.exceptions", status_code=429
            )
        return f"ok:{value}"

    result = retry_rate_limited(RunnableLambda(flaky), initial_delay_s=0.0).invoke("x")
    assert result == "ok:x"
    assert attempts == 3


def test_classify_provider_network_errors() -> None:
    error = make_provider_error("APIConnectionError", "anthropic._exceptions")
    assert classify_model_error(error, "K").code == "network"
