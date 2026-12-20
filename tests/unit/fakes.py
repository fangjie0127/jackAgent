from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from typing import Any

import httpx2
import openai
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, ToolCallChunk
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from pydantic import Field


class ScriptedChatModel(BaseChatModel):
    script: list[AIMessage]
    script_index: int = 0
    bound_tool_names: list[list[str]] = Field(default_factory=list)
    seen_messages: list[list[BaseMessage]] = Field(default_factory=list)
    fail_with: str = ""

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _get_ls_params(self, stop: list[str] | None = None, **kwargs: Any) -> Any:
        return {
            "ls_provider": "openai",
            "ls_model_name": "deepseek-chat",
            "ls_model_type": "chat",
        }

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> Runnable[Any, AIMessage]:
        names: list[str] = []
        for tool in tools:
            name = tool.name if isinstance(tool, BaseTool) else getattr(tool, "name", None)
            names.append(name if isinstance(name, str) else str(tool))
        self.bound_tool_names.append(names)
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.seen_messages.append(list(messages))
        message = self._next_message()
        return ChatResult(generations=[ChatGeneration(message=message)])

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        self.seen_messages.append(list(messages))
        message = self._next_message()
        for chunk in _chunk_message(message):
            yield ChatGenerationChunk(message=chunk)

    def _next_message(self) -> AIMessage:
        if self.fail_with:
            raise make_openai_error(self.fail_with)
        if self.script_index >= len(self.script):
            raise AssertionError("ScriptedChatModel 脚本已用尽")
        message = self.script[self.script_index]
        self.script_index += 1
        return message


def make_openai_error(kind: str) -> Exception:
    request = httpx2.Request("POST", "https://api.example.com/chat/completions")
    if kind == "auth":
        return openai.AuthenticationError(
            "invalid api key",
            response=httpx2.Response(401, request=request),
            body=None,
        )
    if kind == "permission":
        return openai.PermissionDeniedError(
            "permission denied",
            response=httpx2.Response(403, request=request),
            body=None,
        )
    if kind == "rate_limit":
        return openai.RateLimitError(
            "rate limit",
            response=httpx2.Response(429, request=request),
            body=None,
        )
    if kind == "context_length":
        return openai.BadRequestError(
            "This model's maximum context length is 131072 tokens",
            response=httpx2.Response(400, request=request),
            body=None,
        )
    if kind == "network":
        return openai.APIConnectionError(request=request)
    raise ValueError(f"未知错误类型：{kind}")


def _chunk_message(message: AIMessage) -> list[AIMessageChunk]:
    chunks: list[AIMessageChunk] = []
    content = message.content
    if isinstance(content, str) and content:
        size = max(1, len(content) // 3)
        for start in range(0, len(content), size):
            chunks.append(AIMessageChunk(content=content[start : start + size]))
    elif isinstance(content, list) and content:
        chunks.append(AIMessageChunk(content=content))
    tool_call_chunks: list[ToolCallChunk] = [
        {
            "name": call["name"],
            "args": json.dumps(call["args"], ensure_ascii=False),
            "id": call["id"],
            "index": index,
            "type": "tool_call_chunk",
        }
        for index, call in enumerate(message.tool_calls)
    ]
    if tool_call_chunks:
        chunks.append(AIMessageChunk(content="", tool_call_chunks=tool_call_chunks))
    if not chunks:
        chunks.append(AIMessageChunk(content=""))
    if message.usage_metadata:
        usage = dict(message.usage_metadata)
        chunks[-1] = chunks[-1].model_copy(update={"usage_metadata": usage})
    return chunks
