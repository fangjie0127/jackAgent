#!/usr/bin/env python3
"""OpenAI 兼容 mock 模型服务：按请求序号返回预设回复（SSE streaming）。

用法：python3 mock_model.py PORT LOG_PATH [REPLY ...]
- 每个 /v1/chat/completions 请求把完整请求体追加为一行 JSON 到 LOG_PATH。
- 第 N 次请求返回第 N 条 REPLY；耗尽后重复最后一条。
- GET /health 返回 ok，用于就绪判断。

仅供 verify-jackagent 验证运行使用：LLM API 是生产边界，mock 它是合法隔离。
"""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_lock = threading.Lock()
_counter = 0


def make_handler(log_path: str, replies: list[str]) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:  # 静默默认 access log
            pass

        def do_GET(self) -> None:
            if self.path == "/health":
                body = b"ok"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_error(404)

        def do_POST(self) -> None:
            global _counter
            if not self.path.endswith("/chat/completions"):
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
            with _lock:
                index = min(_counter, len(replies) - 1)
                _counter += 1
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
            reply = replies[index]
            model = payload.get("model") or "mock-chat"

            def sse(delta: dict, finish: str | None) -> str:
                chunk = {
                    "id": "mock",
                    "object": "chat.completion.chunk",
                    "model": model,
                    "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
                }
                return f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"

            body = (
                sse({"role": "assistant", "content": reply}, None)
                + sse({}, "stop")
                + "data: [DONE]\n\n"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


def main() -> None:
    port = int(sys.argv[1])
    log_path = sys.argv[2]
    replies = sys.argv[3:] or ["好的，这是模拟回复。"]
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(log_path, replies))
    server.serve_forever()


if __name__ == "__main__":
    main()
