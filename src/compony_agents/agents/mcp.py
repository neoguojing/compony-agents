"""MCP proxy tool factory for business subagents.

Connection declarations live in each business module (``business.mcp_connection``),
not in config files — the business code is the single registration point.
"""

import json
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool, ToolException
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from mcp.types import TextContent


def create_mcp_proxy_tool(
    server_name: str,
    server_config: dict[str, Any],
    allowed_tools: list[str],
) -> BaseTool:
    """Create one business-scoped tool that can invoke only allowlisted MCP tools."""
    transport = server_config.get("transport")
    server_url = server_config.get("url")
    if transport != "streamable_http" or not isinstance(server_url, str) or not server_url:
        raise ValueError(f"MCP server {server_name!r} must use streamable_http with a URL.")
    headers = server_config.get("headers", {})
    if not isinstance(headers, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in headers.items()
    ):
        raise ValueError(f"MCP server {server_name!r} headers must be string pairs.")
    if not allowed_tools:
        raise ValueError(f"MCP server {server_name!r} has no allowlisted tools.")

    async def invoke_mcp_tool(tool_name: str, arguments: dict[str, Any]) -> str:
        if tool_name not in allowed_tools:
            raise ToolException(
                f"Tool {tool_name!r} is not allowed for MCP server {server_name!r}. "
                f"Allowed tool names: {', '.join(allowed_tools)}."
            )
        try:
            async with streamablehttp_client(server_url, headers=headers) as (
                read_stream,
                write_stream,
                _,
            ):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    result = await session.call_tool(tool_name, arguments=arguments)
        except (TimeoutError, ToolException):
            raise
        except Exception as error:
            raise ToolException(
                f"MCP server {server_name!r} call failed: {type(error).__name__}: {error}"
            ) from error
        if result.isError:
            details = "; ".join(
                block.text for block in result.content if isinstance(block, TextContent)
            )
            raise ToolException(f"MCP {server_name}.{tool_name} failed: {details}")
        if result.structuredContent is not None:
            return json.dumps(result.structuredContent, ensure_ascii=False, default=str)
        return "\n".join(block.text for block in result.content if isinstance(block, TextContent))

    return StructuredTool.from_function(
        coroutine=invoke_mcp_tool,
        name=f"{server_name}_mcp",
        description=(
            f"Call the {server_name} MCP service. Allowed tool names: "
            f"{', '.join(allowed_tools)}. Supply the selected tool's arguments as a JSON object. "
            "If a call returns an error, report it to the user instead of retrying the same call."
        ),
        handle_tool_error=True,
    )
