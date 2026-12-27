"""LangChain MCP integration for business subagent tools.

Businesses declare MCP servers in the standard ``MCPConfig`` shape
(``{"mcpServers": {...}}``). :class:`langchain.mcp.MCPAdapter` discovers each
server's tools and adapts them into regular LangChain tools that can be passed
directly to deepagents. The adapted tools keep the adapter's FastMCP client and
open a session per call, so they stay usable after discovery completes.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from langchain.mcp import MCPAdapter
from langchain_core.tools import BaseTool


def mcp_server_url(connection: Mapping[str, Any], server_name: str | None = None) -> str:
    """Return the configured URL for one server inside an ``MCPConfig`` dict."""
    servers = connection.get("mcpServers")
    if not isinstance(servers, Mapping) or not servers:
        return ""
    entry = servers.get(server_name) if server_name is not None else None
    if entry is None:
        entry = next(iter(servers.values()))
    if not isinstance(entry, Mapping):
        return ""
    url = entry.get("url")
    return url if isinstance(url, str) else ""


def _select_tools(tools: list[BaseTool], allowed_tools: Iterable[str]) -> list[BaseTool]:
    allowed = list(allowed_tools)
    if not allowed:
        raise ValueError("An MCP tool allowlist is required.")
    available = {tool.name: tool for tool in tools}
    missing = [name for name in allowed if name not in available]
    if missing:
        raise ValueError(
            "MCP server did not expose allowlisted tool(s): "
            f"{', '.join(missing)}. Available: {', '.join(sorted(available)) or '(none)'}."
        )
    return [available[name] for name in allowed]


async def extract_mcp_tools(target: Any, allowed_tools: Iterable[str]) -> list[BaseTool]:
    """Discover and adapt MCP tools from any ``MCPAdapter`` target.

    ``target`` may be an ``MCPConfig`` dict, an ``http(s)`` URL, a FastMCP
    transport/client, or an in-process FastMCP server (useful in tests).
    """
    async with MCPAdapter(target) as adapter:
        tools = await adapter.list_tools()
    return _select_tools(tools, allowed_tools)


async def load_mcp_tools(
    connection: Mapping[str, Any],
    allowed_tools: Iterable[str],
) -> list[BaseTool]:
    """Load the allowlisted LangChain tools declared by a business MCP connection."""
    return await extract_mcp_tools(dict(connection), allowed_tools)


def _run_sync(factory: Callable[[], Coroutine[Any, Any, Any]]) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(factory())
    # Graph assembly is currently synchronous, but callers may already be inside
    # an event loop (tests or lifespan wiring). Run MCP discovery on a dedicated
    # worker loop; MCPAdapter tools stay callable from the caller's loop.
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(lambda: asyncio.run(factory())).result()


def load_mcp_tools_sync(
    connection: Mapping[str, Any],
    allowed_tools: Iterable[str],
) -> list[BaseTool]:
    """Synchronous wrapper used while assembling tool lists for subagents."""
    return _run_sync(lambda: load_mcp_tools(connection, allowed_tools))
