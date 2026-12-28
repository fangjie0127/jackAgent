from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from types import SimpleNamespace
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


class FakeNotFoundError(Exception):
    def __init__(self, message: str = "not found") -> None:
        super().__init__(message)
        self.status = 404


class FakeProviderError(Exception):
    def __init__(self, message: str, *, status: int) -> None:
        super().__init__(message)
        self.status = status


class FakeHindsightClient:
    def __init__(self) -> None:
        self.results: list[str] = []
        self.stored: list[str] = []
        self.version: str = "1.0.0"
        self.bank_config: dict[str, Any] | None = {"bank_id": "bank"}
        self.bank_error: Exception | None = None
        self.fail_recall: Exception | None = None
        self.fail_retain: Exception | None = None
        self.fail_reflect: Exception | None = None
        self.fail_version: Exception | None = None
        self.operation_id: str | None = "op-1"
        self.operation_ids: list[str] | None = None
        self.reflect_text: str = ""
        self.recall_items: list[Any] = []
        self.recall_response: Any = None
        self.recall_calls: list[dict[str, Any]] = []
        self.retain_calls: list[dict[str, Any]] = []
        self.reflect_calls: list[dict[str, Any]] = []
        self.memory_units: list[Any] = []
        self.reflect_response: Any = None
        self.list_memories_calls: list[dict[str, Any]] = []
        self.list_memories_response: Any = None
        self.fail_list_memories: Exception | None = None
        self.memories: dict[str, Any] = {}
        self.documents: dict[str, Any] = {}
        self.delete_document_response: Any = None
        self.get_memory_calls: list[dict[str, str]] = []
        self.get_document_calls: list[dict[str, str]] = []
        self.update_memory_calls: list[dict[str, Any]] = []
        self.fail_update_memory: Exception | None = None
        self.update_memory_response: Any = None
        self.delete_document_calls: list[dict[str, str]] = []
        self.delete_bank_response: Any = SimpleNamespace(success=True, deleted_count=1)
        self.fail_get_memory: Exception | None = None
        self.fail_get_document: Exception | None = None
        self.fail_delete_document: Exception | None = None
        self.delete_bank_calls: list[dict[str, str]] = []
        self.fail_delete_bank: Exception | None = None
        self.closed: bool = False

    def close(self) -> None:
        self.closed = True

    def recall(self, *, bank_id: str, query: str, budget: str, max_tokens: int) -> Any:
        self.recall_calls.append(
            {
                "bank_id": bank_id,
                "query": query,
                "budget": budget,
                "max_tokens": max_tokens,
            }
        )
        if self.fail_recall is not None:
            raise self.fail_recall
        if self.recall_response is not None:
            return self.recall_response
        if self.recall_items:
            return SimpleNamespace(results=list(self.recall_items))
        texts = list(self.results) if self.results else list(self.stored)
        return SimpleNamespace(
            results=[
                SimpleNamespace(
                    id=f"test-memory-{index}",
                    text=text,
                    tags=["source:chat"],
                    mentioned_at=f"2026-01-01T00:00:{index:02d}+00:00",
                    document_id=f"test-document-{index}",
                )
                for index, text in enumerate(texts, start=1)
            ]
        )

    def retain(
        self,
        *,
        bank_id: str,
        content: str,
        tags: list[str] | None,
        retain_async: bool,
        context: str | None = None,
        timestamp: str | None = None,
    ) -> Any:
        self.retain_calls.append(
            {
                "bank_id": bank_id,
                "content": content,
                "tags": list(tags) if tags is not None else None,
                "retain_async": retain_async,
                "context": context,
                "timestamp": timestamp,
            }
        )
        if self.fail_retain is not None:
            raise self.fail_retain
        self.stored.append(content)
        return SimpleNamespace(operation_id=self.operation_id, operation_ids=self.operation_ids)

    def reflect(self, *, bank_id: str, query: str, budget: str, max_tokens: int) -> Any:
        self.reflect_calls.append(
            {
                "bank_id": bank_id,
                "query": query,
                "budget": budget,
                "max_tokens": max_tokens,
            }
        )
        if self.fail_reflect is not None:
            raise self.fail_reflect
        if self.reflect_response is not None:
            return self.reflect_response
        return SimpleNamespace(text=self.reflect_text)

    def get_version(self) -> Any:
        if self.fail_version is not None:
            raise self.fail_version
        return SimpleNamespace(api_version=self.version)

    def get_bank_config(self, bank_id: str) -> dict[str, Any]:
        if self.bank_error is not None:
            raise self.bank_error
        if self.bank_config is None:
            raise FakeNotFoundError(f"bank {bank_id} not found")
        return self.bank_config

    def list_memories(
        self,
        *,
        bank_id: str,
        search_query: str | None = None,
        limit: int = 100,
        offset: int = 0,
        state: str | None = None,
    ) -> Any:
        self.list_memories_calls.append(
            {
                "bank_id": bank_id,
                "search_query": search_query,
                "limit": limit,
                "offset": offset,
                "state": state,
            }
        )
        if self.fail_list_memories is not None:
            raise self.fail_list_memories
        matches = list(self.memory_units)
        if state == "valid":
            matches = [item for item in matches if getattr(item, "state", "valid") == "valid"]
        if search_query:
            matches = [
                item
                for item in matches
                if search_query.lower() in str(getattr(item, "text", "")).lower()
            ]
        page = matches[offset : offset + limit]
        if self.list_memories_response is not None:
            return self.list_memories_response
        return SimpleNamespace(
            items=page,
            total=len(matches),
            limit=limit,
            offset=offset,
        )

    def get_memory(self, *, bank_id: str, memory_id: str) -> Any:
        self.get_memory_calls.append({"bank_id": bank_id, "memory_id": memory_id})
        if self.fail_get_memory is not None:
            raise self.fail_get_memory
        memory = self.memories.get(memory_id)
        if memory is None:
            raise FakeNotFoundError(f"memory {memory_id} not found")
        return memory

    def update_memory(self, *, bank_id: str, memory_id: str, request: Any) -> Any:
        self.update_memory_calls.append(
            {"bank_id": bank_id, "memory_id": memory_id, "request": request}
        )
        if self.fail_update_memory is not None:
            raise self.fail_update_memory
        if self.update_memory_response is not None:
            return self.update_memory_response
        memory = self.memories.get(memory_id)
        if memory is None:
            raise FakeNotFoundError(f"memory {memory_id} not found")
        memory.state = "invalidated"
        return memory

    def get_document(self, *, bank_id: str, document_id: str) -> Any:
        self.get_document_calls.append({"bank_id": bank_id, "document_id": document_id})
        if self.fail_get_document is not None:
            raise self.fail_get_document
        document = self.documents.get(document_id)
        if document is None:
            raise FakeNotFoundError(f"document {document_id} not found")
        return document

    def delete_document(self, *, bank_id: str, document_id: str) -> Any:
        self.delete_document_calls.append({"bank_id": bank_id, "document_id": document_id})
        if self.fail_delete_document is not None:
            raise self.fail_delete_document
        return self.delete_document_response

    def delete_bank(self, *, bank_id: str) -> Any:
        self.delete_bank_calls.append({"bank_id": bank_id})
        if self.fail_delete_bank is not None:
            raise self.fail_delete_bank
        return self.delete_bank_response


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
