from __future__ import annotations

from importlib import import_module
from typing import Any, Literal, TypeVar, cast

import httpx
import openai
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import Runnable
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from jackagent.config import ConfigError, ModelConfig

ModelErrorCode = Literal[
    "auth", "rate_limit", "context_length", "network", "unknown", "tool_calling"
]

RATE_LIMIT_INITIAL_DELAY_S = 1.0
_RATE_LIMIT_MAX_ATTEMPTS = 4
_CONTEXT_LENGTH_HINTS = (
    "context length",
    "context_length",
    "maximum context",
    "too many tokens",
    "token limit",
    "context window",
    "context overflow",
)
_HTTPX_NETWORK_ERROR_NAMES = frozenset(
    {
        "TransportError",
        "TimeoutException",
        "NetworkError",
        "Timeout",
        "ConnectError",
        "ConnectTimeout",
        "ReadTimeout",
        "WriteTimeout",
        "PoolTimeout",
        "ProxyError",
        "RemoteProtocolError",
    }
)

InputT = TypeVar("InputT")
OutputT = TypeVar("OutputT")


class ModelError(Exception):
    def __init__(self, code: ModelErrorCode, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def classify_model_error(exc: BaseException, env_var: str) -> ModelError:
    if isinstance(exc, ModelError):
        return exc
    chain = _exception_chain(exc)
    auth_errors = (openai.AuthenticationError, openai.PermissionDeniedError)
    if any(isinstance(node, auth_errors) for node in chain):
        return ModelError(
            "auth",
            f"模型鉴权失败：请检查环境变量 {env_var} 中的 API Key 是否正确、有效且有权访问该模型。",
        )
    if any(_is_rate_limit_error(node) for node in chain):
        return ModelError(
            "rate_limit",
            "模型请求被限流：已按指数退避重试 3 次仍失败，请稍后再试或降低请求频率。",
        )
    if any(_is_context_length_error(node) for node in chain):
        return ModelError(
            "context_length",
            "上下文长度超出模型限制：请缩短输入或减少历史消息后重试。",
        )
    if any(_is_network_error(node) for node in chain):
        return ModelError(
            "network",
            "网络错误：无法连接模型服务，请检查网络连接与 base_url 配置后重试。",
        )
    return ModelError("unknown", f"模型调用失败：{exc}")


def retry_rate_limited(
    runnable: Runnable[InputT, OutputT],
    *,
    initial_delay_s: float,
) -> Runnable[InputT, OutputT]:
    return runnable.with_retry(
        retry_if_exception_type=_is_rate_limit_error,
        wait_exponential_jitter=True,
        exponential_jitter_params={
            "initial": initial_delay_s,
            "max": 8.0,
            "exp_base": 2.0,
            "jitter": 0.0,
        },
        stop_after_attempt=_RATE_LIMIT_MAX_ATTEMPTS,
    )


class _RetryingChatOpenAI(ChatOpenAI):
    def bind_tools(self, tools: Any, **kwargs: Any) -> Runnable[Any, AIMessage]:
        bound = super().bind_tools(tools, **kwargs)
        return retry_rate_limited(bound, initial_delay_s=RATE_LIMIT_INITIAL_DELAY_S)


def build_chat_model(model_config: ModelConfig, api_key: str, model_name: str) -> BaseChatModel:
    if model_config.provider == "openai":
        return _RetryingChatOpenAI(
            model=model_name,
            base_url=model_config.base_url or None,
            api_key=SecretStr(api_key),
            temperature=model_config.temperature,
            max_completion_tokens=model_config.max_output_tokens,
            max_retries=0,
            streaming=True,
            stream_usage=True,
        )
    if model_config.provider == "litellm":
        return _build_litellm_model(model_config, api_key, model_name)
    raise ConfigError(f"不支持的模型 provider：{model_config.provider}")


def probe_connectivity(model: BaseChatModel, env_var: str) -> None:
    try:
        retry_rate_limited(model, initial_delay_s=RATE_LIMIT_INITIAL_DELAY_S).invoke(
            [HumanMessage(content="请回复 OK")]
        )
    except Exception as exc:
        raise classify_model_error(exc, env_var) from exc


def probe_tool_calling(model: BaseChatModel, env_var: str) -> None:
    try:
        bound = model.bind_tools([_probe_ping])
        response = bound.invoke(
            [HumanMessage(content="请调用 probe_ping 工具，把 text 参数设为 pong。")]
        )
    except Exception as exc:
        raise classify_model_error(exc, env_var) from exc
    if not isinstance(response, AIMessage) or not response.tool_calls:
        raise ModelError(
            "tool_calling",
            "模型未返回工具调用：当前模型可能不支持工具调用，请更换模型。",
        )


@tool("probe_ping")
def _probe_ping(text: str) -> str:
    """回显输入文本。"""
    return text


def _build_litellm_model(model_config: ModelConfig, api_key: str, model_name: str) -> BaseChatModel:
    try:
        module = import_module("langchain_litellm")
    except ImportError as exc:
        raise ConfigError(
            "未安装 langchain-litellm，请执行：pip install 'jackagent[litellm]'"
        ) from exc
    chat_cls = cast(Any, module).ChatLiteLLM
    kwargs: dict[str, Any] = {
        "model": model_name,
        "api_key": api_key,
        "temperature": model_config.temperature,
        "max_tokens": model_config.max_output_tokens,
    }
    if model_config.base_url:
        kwargs["api_base"] = model_config.base_url
    return cast(BaseChatModel, _make_retrying_litellm_cls(chat_cls)(**kwargs))


def _make_retrying_litellm_cls(chat_cls: Any) -> Any:
    def bind_tools(self: Any, tools: Any, **kwargs: Any) -> Runnable[Any, AIMessage]:
        bound = chat_cls.bind_tools(self, tools, **kwargs)
        return retry_rate_limited(bound, initial_delay_s=RATE_LIMIT_INITIAL_DELAY_S)

    return type("_RetryingChatLiteLLM", (chat_cls,), {"bind_tools": bind_tools})


def _exception_chain(exc: BaseException) -> list[BaseException]:
    chain: list[BaseException] = []
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__ if current.__cause__ is not None else current.__context__
    return chain


def _is_rate_limit_error(exc: BaseException) -> bool:
    if isinstance(exc, openai.RateLimitError):
        return True
    cls = type(exc)
    return cls.__name__ == "RateLimitError" and cls.__module__.startswith("litellm")


def _is_context_length_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    if any(hint in text for hint in _CONTEXT_LENGTH_HINTS):
        return True
    return any(base.__name__ == "ContextOverflowError" for base in type(exc).__mro__)


def _is_network_error(exc: BaseException) -> bool:
    if isinstance(
        exc,
        (
            openai.APIConnectionError,
            openai.APITimeoutError,
            httpx.TransportError,
            httpx.TimeoutException,
            TimeoutError,
            ConnectionError,
        ),
    ):
        return True
    module = type(exc).__module__.split(".", 1)[0]
    return module in {"httpx", "httpx2"} and type(exc).__name__ in _HTTPX_NETWORK_ERROR_NAMES
