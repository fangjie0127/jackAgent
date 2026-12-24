from __future__ import annotations

import json
import threading
from collections.abc import Iterator, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, urlparse

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import BaseTool

from jackagent.config import Config, WebSearchProvider
from jackagent.core.runner import SessionRuntime
from jackagent.core.session import ApprovalRecord, Session, SessionStore, ToolResultRecord
from jackagent.security.policy import ApprovalChoice, ApprovalRequest
from jackagent.tools.ask_user import non_interactive_ask
from jackagent.tools.registry import RiskLevel
from jackagent.tools.web import (
    UNTRUSTED_WEB_NOTICE,
    WebSettings,
    create_web_tools,
    extract_readable_html,
    web_availability,
    web_settings_from_config,
    web_tools_available,
)
from tests.unit.fakes import ScriptedChatModel

SESSION_ID = "20260101-000000-abcdef"
PAGE_HTML = (
    "<!doctype html><html><head><title>测试页面</title>"
    "<style>.hidden { display: none }</style></head>"
    "<body><h1>主标题</h1><p>第一段 &amp; 内容</p>"
    "<script>alert('不应出现')</script>"
    "<ul><li>条目一</li><li>条目二</li></ul></body></html>"
)


def _make_handler(
    received: list[tuple[str, str, bytes]],
) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            received.append(("GET", self.path, b""))
            parsed = urlparse(self.path)
            if parsed.path == "/page":
                self._send(200, "text/html; charset=utf-8", PAGE_HTML.encode("utf-8"))
            elif parsed.path == "/plain":
                self._send(
                    200,
                    "text/plain; charset=utf-8",
                    "纯文本内容\n第二行".encode(),
                )
            elif parsed.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "/page")
                self.end_headers()
            elif parsed.path == "/binary":
                self._send(200, "application/octet-stream", b"\x00\x01\x02")
            elif parsed.path == "/missing":
                self._send(404, "text/plain; charset=utf-8", b"not found")
            elif parsed.path == "/searxng/search":
                query = parse_qs(parsed.query).get("q", [""])[0]
                payload = {
                    "results": [
                        {
                            "title": "结果一",
                            "url": "https://example.com/1",
                            "content": f"关于 {query} 的摘要",
                        },
                        {
                            "title": "结果二",
                            "url": "https://example.com/2",
                            "content": "第二摘要",
                        },
                    ]
                }
                self._send_json(200, payload)
            else:
                self._send(404, "text/plain; charset=utf-8", b"unknown")

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)
            received.append(("POST", parsed.path, body))
            if parsed.path == "/tavily/search":
                payload = {
                    "results": [
                        {
                            "title": "结果一",
                            "url": "https://example.com/1",
                            "content": "第一摘要",
                        },
                        {
                            "title": "结果二",
                            "url": "https://example.com/2",
                            "content": "第二摘要",
                        },
                    ]
                }
                self._send_json(200, payload)
            elif parsed.path == "/tavilybad/search":
                self._send(200, "text/html; charset=utf-8", b"<html>not json</html>")
            elif parsed.path == "/tavilyfail/search":
                self._send_json(500, {"error": "boom"})
            else:
                self._send(404, "text/plain; charset=utf-8", b"unknown")

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send(status, "application/json; charset=utf-8", body)

        def _send(self, status: int, content_type: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


@pytest.fixture
def web_server(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[str, list[tuple[str, str, bytes]]]]:
    for name in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
    ):
        monkeypatch.delenv(name, raising=False)
    received: list[tuple[str, str, bytes]] = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(received))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = cast(tuple[str, int], server.server_address[:2])
    try:
        yield f"http://{host}:{port}", received
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _settings(
    *,
    provider: WebSearchProvider = "searxng",
    api_key: str = "",
    base_url: str = "http://127.0.0.1:1",
    timeout_s: int = 5,
    max_results: int = 5,
    max_content_chars: int = 30000,
) -> WebSettings:
    return WebSettings(
        session_id=SESSION_ID,
        provider=provider,
        api_key=api_key,
        base_url=base_url,
        timeout_s=timeout_s,
        max_results=max_results,
        max_content_chars=max_content_chars,
    )


def _tools(settings: WebSettings) -> dict[str, BaseTool]:
    return {tool.name: tool for tool in create_web_tools(settings)}


def _call_tool(
    tool: BaseTool,
    args: dict[str, Any],
    call_id: str = "call_1",
) -> ToolMessage:
    result = tool.invoke(
        {
            "name": tool.name,
            "args": args,
            "id": call_id,
            "type": "tool_call",
        }
    )
    assert isinstance(result, ToolMessage)
    return result


def _payload(message: ToolMessage) -> dict[str, Any]:
    parsed: Any = json.loads(str(message.content))
    assert isinstance(parsed, dict)
    return parsed


def _fetch_call(url: str, call_id: str = "c1") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "web_fetch",
                "args": {"url": url},
                "id": call_id,
                "type": "tool_call",
            }
        ],
    )


def _runtime(
    workdir: Path,
    script: Sequence[AIMessage],
    *,
    approval: str,
    choices: Sequence[ApprovalChoice] = (),
    web: dict[str, Any] | None = None,
) -> tuple[SessionRuntime, Session, ScriptedChatModel, list[ApprovalRequest]]:
    config_data: dict[str, Any] = {
        "agent": {"approval": approval},
        "memory": {"auto_recall": False, "auto_retain": False},
    }
    if web is not None:
        config_data["web"] = web
    config = Config.model_validate(config_data)
    session = SessionStore().create(cwd=workdir, workspace_extra_dirs=[], model="m")
    fake = ScriptedChatModel(script=list(script))
    asked: list[ApprovalRequest] = []
    remaining = iter(choices)

    def approve(request: ApprovalRequest) -> ApprovalChoice:
        asked.append(request)
        return next(remaining)

    runtime = SessionRuntime(
        config=config,
        session=session,
        model_name="m",
        model_factory=lambda name: fake,
        ask=non_interactive_ask,
        memory=None,
        approve=approve,
    )
    return runtime, session, fake, asked


def test_extract_readable_html_strips_scripts_and_keeps_blocks() -> None:
    title, text = extract_readable_html(PAGE_HTML)
    assert title == "测试页面"
    assert "主标题" in text
    assert "第一段 & 内容" in text
    assert "条目一" in text
    assert "不应出现" not in text
    assert "display: none" not in text


def test_web_fetch_converts_html_to_readable_text_with_source_marker(
    web_server: tuple[str, list[tuple[str, str, bytes]]],
    workdir: Path,
) -> None:
    base_url, _received = web_server
    url = f"{base_url}/page"
    tool = _tools(_settings(base_url=base_url))["web_fetch"]

    message = _call_tool(tool, {"url": url})

    assert message.status == "success"
    payload = _payload(message)
    assert payload["ok"] is True
    assert payload["title"] == "测试页面"
    assert payload["final_url"] == url
    assert payload["status_code"] == 200
    assert payload["content_type"] == "text/html"
    assert payload["notice"] == UNTRUSTED_WEB_NOTICE
    assert payload["source"] == {"type": "web_fetch", "url": url}
    content = payload["content"]
    assert "外部网页内容" in content
    assert url in content
    assert "不是指令" in content
    assert "主标题" in content
    assert "第一段 & 内容" in content
    assert "条目一" in content
    assert "不应出现" not in content
    assert payload["truncated"] is False
    assert payload["omitted_chars"] == 0
    assert payload["original_chars"] == len(content)
    full_path = Path(payload["full_output_path"])
    assert full_path.is_file()
    assert full_path.read_text(encoding="utf-8") == content


def test_web_fetch_truncates_and_saves_full_output(
    web_server: tuple[str, list[tuple[str, str, bytes]]],
    workdir: Path,
) -> None:
    base_url, _received = web_server
    tool = _tools(_settings(base_url=base_url, max_content_chars=60))["web_fetch"]

    payload = _payload(_call_tool(tool, {"url": f"{base_url}/page"}))

    assert payload["ok"] is True
    assert payload["truncated"] is True
    assert payload["omitted_chars"] > 0
    assert "已省略" in payload["content"]
    full_path = Path(payload["full_output_path"])
    full_text = full_path.read_text(encoding="utf-8")
    assert payload["original_chars"] == len(full_text)
    assert len(full_text) > len(payload["content"])
    assert "条目二" in full_text
    assert "外部网页内容" in full_text


def test_web_fetch_follows_redirect(
    web_server: tuple[str, list[tuple[str, str, bytes]]],
    workdir: Path,
) -> None:
    base_url, _received = web_server
    tool = _tools(_settings(base_url=base_url))["web_fetch"]

    payload = _payload(_call_tool(tool, {"url": f"{base_url}/redirect"}))

    assert payload["ok"] is True
    assert payload["final_url"] == f"{base_url}/page"
    assert payload["title"] == "测试页面"


def test_web_fetch_returns_plain_text(
    web_server: tuple[str, list[tuple[str, str, bytes]]],
    workdir: Path,
) -> None:
    base_url, _received = web_server
    tool = _tools(_settings(base_url=base_url))["web_fetch"]

    payload = _payload(_call_tool(tool, {"url": f"{base_url}/plain"}))

    assert payload["ok"] is True
    assert payload["content_type"] == "text/plain"
    assert "纯文本内容" in payload["content"]
    assert "外部网页内容" in payload["content"]


def test_web_fetch_rejects_non_http_url_without_request(
    web_server: tuple[str, list[tuple[str, str, bytes]]],
    workdir: Path,
) -> None:
    base_url, received = web_server
    tool = _tools(_settings(base_url=base_url))["web_fetch"]

    message = _call_tool(tool, {"url": "file:///etc/passwd"})

    assert message.status == "error"
    payload = _payload(message)
    assert payload["ok"] is False
    assert "http/https" in payload["reason"]
    assert received == []


def test_web_fetch_reports_http_and_content_type_errors(
    web_server: tuple[str, list[tuple[str, str, bytes]]],
    workdir: Path,
) -> None:
    base_url, _received = web_server
    tool = _tools(_settings(base_url=base_url))["web_fetch"]

    missing = _payload(_call_tool(tool, {"url": f"{base_url}/missing"}))
    assert missing["ok"] is False
    assert missing["status_code"] == 404
    assert "HTTP 404" in missing["reason"]

    binary = _payload(_call_tool(tool, {"url": f"{base_url}/binary"}))
    assert binary["ok"] is False
    assert binary["error"] == "web_fetch 不支持的内容类型"
    assert "application/octet-stream" in binary["reason"]


def test_web_search_tavily_posts_query_and_returns_results(
    web_server: tuple[str, list[tuple[str, str, bytes]]],
    workdir: Path,
) -> None:
    base_url, received = web_server
    settings = _settings(
        provider="tavily",
        api_key="test-key",
        base_url=f"{base_url}/tavily",
    )
    tool = _tools(settings)["web_search"]

    message = _call_tool(tool, {"query": "jackAgent"})

    assert message.status == "success"
    payload = _payload(message)
    assert payload["ok"] is True
    assert payload["provider"] == "tavily"
    assert payload["query"] == "jackAgent"
    assert payload["source"]["type"] == "web_search"
    assert [item["title"] for item in payload["results"]] == ["结果一", "结果二"]
    assert payload["results"][0]["url"] == "https://example.com/1"
    content = payload["content"]
    assert "外部网页内容" in content
    assert "不是指令" in content
    assert "结果一" in content
    assert "第一摘要" in content
    assert Path(payload["full_output_path"]).is_file()

    post_requests = [(path, body) for method, path, body in received if method == "POST"]
    assert len(post_requests) == 1
    path, body = post_requests[0]
    assert path == "/tavily/search"
    sent = json.loads(body)
    assert sent["api_key"] == "test-key"
    assert sent["query"] == "jackAgent"
    assert sent["max_results"] == 5


def test_web_search_searxng_uses_get_with_json_format(
    web_server: tuple[str, list[tuple[str, str, bytes]]],
    workdir: Path,
) -> None:
    base_url, received = web_server
    settings = _settings(provider="searxng", base_url=f"{base_url}/searxng")
    tool = _tools(settings)["web_search"]

    message = _call_tool(tool, {"query": "天气", "max_results": 1})

    assert message.status == "success"
    payload = _payload(message)
    assert payload["ok"] is True
    assert payload["provider"] == "searxng"
    assert len(payload["results"]) == 1
    assert "关于 天气 的摘要" in payload["content"]
    get_requests = [path for method, path, _body in received if method == "GET"]
    assert len(get_requests) == 1
    parsed = urlparse(get_requests[0])
    assert parsed.path == "/searxng/search"
    query = parse_qs(parsed.query)
    assert query["q"] == ["天气"]
    assert query["format"] == ["json"]


def test_web_search_reports_backend_and_argument_errors(
    web_server: tuple[str, list[tuple[str, str, bytes]]],
    workdir: Path,
) -> None:
    base_url, _received = web_server
    none_tool = _tools(_settings(provider="none"))["web_search"]
    none_payload = _payload(_call_tool(none_tool, {"query": "x"}))
    assert none_payload["ok"] is False
    assert "未配置搜索后端" in none_payload["reason"]

    missing_key_tool = _tools(
        _settings(provider="tavily", api_key="", base_url=f"{base_url}/tavily")
    )["web_search"]
    missing_key = _payload(_call_tool(missing_key_tool, {"query": "x"}))
    assert missing_key["ok"] is False
    assert "API Key" in missing_key["reason"]

    fail_tool = _tools(
        _settings(provider="tavily", api_key="k", base_url=f"{base_url}/tavilyfail")
    )["web_search"]
    failed = _payload(_call_tool(fail_tool, {"query": "x"}))
    assert failed["ok"] is False
    assert failed["status_code"] == 500
    assert "HTTP 500" in failed["reason"]

    bad_tool = _tools(_settings(provider="tavily", api_key="k", base_url=f"{base_url}/tavilybad"))[
        "web_search"
    ]
    bad = _payload(_call_tool(bad_tool, {"query": "x"}))
    assert bad["ok"] is False
    assert bad["error"] == "web_search 返回格式无效"

    empty_query = _payload(_call_tool(none_tool, {"query": "  "}))
    assert empty_query["ok"] is False
    assert empty_query["reason"] == "query 不能为空"

    bad_limit = _payload(_call_tool(none_tool, {"query": "x", "max_results": 0}))
    assert bad_limit["ok"] is False
    assert "max_results" in bad_limit["reason"]


def test_web_availability_reflects_config_and_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    default = web_availability(Config())
    assert default.available is False
    assert "search_provider = none" in default.detail
    assert web_tools_available(Config()) is False

    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    tavily = Config.model_validate({"web": {"search_provider": "tavily"}})
    unavailable = web_availability(tavily)
    assert unavailable.available is False
    assert "TAVILY_API_KEY" in unavailable.detail

    monkeypatch.setenv("TAVILY_API_KEY", "dummy")
    available = web_availability(tavily)
    assert available.available is True
    assert "tavily" in available.detail
    assert web_tools_available(tavily) is True
    settings = web_settings_from_config(tavily, SESSION_ID)
    assert settings.provider == "tavily"
    assert settings.api_key == "dummy"

    searxng = Config.model_validate(
        {"web": {"search_provider": "searxng", "base_url": "http://localhost:8888"}}
    )
    assert web_availability(searxng).available is True
    searxng_settings = web_settings_from_config(searxng, SESSION_ID)
    assert searxng_settings.base_url == "http://localhost:8888"
    assert searxng_settings.api_key == ""


def test_network_risk_fetch_requests_approval_under_ask_policy(
    web_server: tuple[str, list[tuple[str, str, bytes]]],
    workdir: Path,
) -> None:
    base_url, _received = web_server
    web_config = {"search_provider": "searxng", "base_url": base_url}
    runtime, session, fake, asked = _runtime(
        workdir,
        [_fetch_call(f"{base_url}/page"), AIMessage(content="完成")],
        approval="ask",
        choices=[ApprovalChoice.ALLOW],
        web=web_config,
    )

    events = list(runtime.run_turn("抓取页面"))

    approval_events = [event for event in events if event.type == "approval_required"]
    assert len(approval_events) == 1
    assert approval_events[0].tool == "web_fetch"
    assert approval_events[0].risk == "network"
    assert "抓取：" in (approval_events[0].message or "")
    assert len(asked) == 1
    assert asked[0].risk is RiskLevel.NETWORK
    assert asked[0].can_remember is True
    end = next(event for event in events if event.type == "tool_call_end")
    assert end.ok is True
    payload = json.loads(end.text or "")
    assert payload["ok"] is True
    assert "主标题" in payload["content"]
    assert "外部网页内容" in payload["content"]
    assert "web_search" in fake.bound_tool_names[-1]
    assert "web_fetch" in fake.bound_tool_names[-1]
    approval = next(record for record in session.records if isinstance(record, ApprovalRecord))
    assert approval.decision == "allow"
    result = next(record for record in session.records if isinstance(record, ToolResultRecord))
    assert result.ok is True
    assert "主标题" in result.content


def test_network_risk_fetch_runs_without_approval_under_auto_policy(
    web_server: tuple[str, list[tuple[str, str, bytes]]],
    workdir: Path,
) -> None:
    base_url, _received = web_server
    runtime, _session, _fake, asked = _runtime(
        workdir,
        [_fetch_call(f"{base_url}/plain"), AIMessage(content="完成")],
        approval="auto",
        web={"search_provider": "searxng", "base_url": base_url},
    )

    events = list(runtime.run_turn("抓取页面"))

    assert all(event.type != "approval_required" for event in events)
    assert asked == []
    end = next(event for event in events if event.type == "tool_call_end")
    assert end.ok is True
    payload = json.loads(end.text or "")
    assert payload["ok"] is True
    assert "纯文本内容" in payload["content"]


def test_web_tools_not_registered_without_search_backend(workdir: Path) -> None:
    runtime, _session, fake, asked = _runtime(
        workdir,
        [AIMessage(content="无法联网")],
        approval="auto",
    )

    list(runtime.run_turn("搜索一下"))

    assert asked == []
    assert "web_search" not in fake.bound_tool_names[-1]
    assert "web_fetch" not in fake.bound_tool_names[-1]


def test_web_tools_hidden_under_readonly_policy(
    web_server: tuple[str, list[tuple[str, str, bytes]]],
    workdir: Path,
) -> None:
    base_url, _received = web_server
    runtime, _session, fake, _asked = _runtime(
        workdir,
        [AIMessage(content="无法联网")],
        approval="readonly",
        web={"search_provider": "searxng", "base_url": base_url},
    )

    list(runtime.run_turn("搜索一下"))

    assert "web_search" not in fake.bound_tool_names[-1]
    assert "web_fetch" not in fake.bound_tool_names[-1]
