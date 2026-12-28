"""Smoke-test an MCP Streamable HTTP service.

Examples:
    uv run python scripts/smoke_mcp.py --url http://localhost:4000/resume_mcp/mcp \
        --api-key "$LITELLM_MASTER_KEY"

    uv run python scripts/smoke_mcp.py --url http://localhost:4000/resume_mcp/mcp \
        --api-key "$LITELLM_MASTER_KEY" \
        --tool search_resumes --args '{"query": "", "limit": 5}'
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from typing import Any
from uuid import uuid4

from langchain.mcp import MCPAdapter
from langchain_core.messages import ToolCall, ToolMessage

DEFAULT_URL = "http://localhost:4000/resume_mcp/mcp"


def _connection(url: str, api_key: str) -> dict[str, Any]:
    headers: dict[str, str] = {}
    if api_key:
        headers["x-litellm-api-key"] = f"Bearer {api_key}"
    return {"mcpServers": {"service": {"url": url, "headers": headers}}}


async def _smoke(args: argparse.Namespace) -> None:
    api_key = args.api_key or os.getenv("LITELLM_MASTER_KEY", "")
    async with MCPAdapter(_connection(args.url, api_key)) as adapter:
        tools = await adapter.list_tools()
        names = sorted(tool.name for tool in tools)
        print(f"MCP server OK: {len(names)} tool(s)")
        for name in names:
            print(f"  - {name}")
        if not names:
            raise SystemExit("MCP server exposed no tools.")
        if not args.tool:
            return

        tool = next((item for item in tools if item.name == args.tool), None)
        if tool is None:
            raise SystemExit(f"Unknown tool {args.tool!r}. Available: {', '.join(names)}")
        try:
            tool_args = json.loads(args.args)
        except json.JSONDecodeError as error:
            raise SystemExit(f"--args must be a JSON object: {error}") from error
        if not isinstance(tool_args, dict):
            raise SystemExit("--args must be a JSON object.")

        message = await tool.ainvoke(
            ToolCall(
                name=args.tool,
                args=tool_args,
                id=f"smoke-{uuid4()}",
                type="tool_call",
            )
        )
        if not isinstance(message, ToolMessage):
            raise SystemExit(f"Unexpected tool result type: {type(message).__name__}")
        if message.status != "success":
            raise SystemExit(f"Tool call failed: {message.text}")
        print(f"CALL {args.tool} OK")
        print(message.text or json.dumps(message.artifact, ensure_ascii=False, default=str))


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--url", default=DEFAULT_URL, help=f"MCP endpoint (default: {DEFAULT_URL})")
    parser.add_argument(
        "--api-key",
        default="",
        help="LiteLLM master key, sent as x-litellm-api-key (default: $LITELLM_MASTER_KEY)",
    )
    parser.add_argument("--tool", default="", help="Optional tool name to call after listing")
    parser.add_argument("--args", default="{}", help="JSON object of arguments for --tool")
    asyncio.run(_smoke(parser.parse_args()))


if __name__ == "__main__":
    main()
