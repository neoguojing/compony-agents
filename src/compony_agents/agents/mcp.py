import json
import os
import tomllib
from pathlib import Path
from string import Template
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool, ToolException
from langchain_mcp_adapters.client import MultiServerMCPClient
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from mcp.types import TextContent

from compony_agents.settings import get_settings


def _expand_environment(value: Any, environment: dict[str, str] | None = None) -> Any:
    variables = environment or os.environ
    if isinstance(value, str):
        return Template(value).substitute(variables)
    if isinstance(value, list):
        return [_expand_environment(item, variables) for item in value]
    if isinstance(value, dict):
        return {key: _expand_environment(item, variables) for key, item in value.items()}
    return value


def _mcp_environment() -> dict[str, str]:
    settings = get_settings()
    return {
        **os.environ,
        "LITELLM_MASTER_KEY": getattr(settings, "litellm_master_key", ""),
        "RESUME_MCP_URL": getattr(settings, "resume_mcp_url", ""),
    }


async def load_mcp_tools(config_path: Path | str | None = None) -> list[BaseTool]:
    path = Path(config_path) if config_path is not None else get_settings().mcp_config_path
    with path.open("rb") as config_file:
        config = tomllib.load(config_file)
    servers = _expand_environment(config.get("servers", {}), _mcp_environment())
    if not isinstance(servers, dict):
        raise ValueError("MCP configuration must define a [servers] table")
    if not servers:
        return []

    client = MultiServerMCPClient(servers)
    return await client.get_tools()


def create_mcp_proxy_tool(
    server_name: str,
    server_config: dict[str, Any],
    allowed_tools: list[str],
) -> BaseTool:
    """Create one module-scoped tool that can invoke only allowlisted MCP tools."""
    transport = server_config.get("transport")
    server_url = server_config.get("url")
    if transport != "streamable_http" or not isinstance(server_url, str):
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


def load_mcp_server_config(
    server_name: str,
    config_path: Path | str | None = None,
) -> dict[str, Any]:
    path = Path(config_path) if config_path is not None else get_settings().mcp_config_path
    with path.open("rb") as config_file:
        config = tomllib.load(config_file)
    servers = _expand_environment(config.get("servers", {}), _mcp_environment())
    server_config = servers.get(server_name) if isinstance(servers, dict) else None
    if not isinstance(server_config, dict):
        raise LookupError(f"MCP server {server_name!r} is not configured in {path}.")
    return server_config
