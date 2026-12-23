from __future__ import annotations

import argparse
import os

from mcp.server.mcpserver import MCPServer

LONG_TOOL_NAME = "very_long_mcp_tool_name_that_exceeds_the_sixty_four_character_limit"

server = MCPServer("echo")


@server.tool()
def echo(text: str) -> str:
    """原样返回输入文本。"""
    return text


@server.tool()
def add(a: int, b: int) -> int:
    """计算两个整数之和。"""
    return a + b


@server.tool()
def fail() -> str:
    """总是抛出错误。"""
    raise RuntimeError("echo server 故意失败")


@server.tool()
def get_env(name: str) -> str:
    """读取 server 进程的环境变量。"""
    return os.environ.get(name, "")


@server.tool()
def current_dir() -> str:
    """返回 server 进程的当前工作目录。"""
    return os.getcwd()


@server.tool()
def no_doc(text: str) -> str:
    return text


@server.tool(name=LONG_TOOL_NAME)
def long_tool() -> str:
    """工具名超过 64 字符用于测试截断。"""
    return "long"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--http", action="store_true")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    if args.http:
        server.run(transport="streamable-http", host="127.0.0.1", port=args.port)
    else:
        server.run()


if __name__ == "__main__":
    main()
