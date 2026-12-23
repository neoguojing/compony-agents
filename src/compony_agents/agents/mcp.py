import os
import tomllib
from pathlib import Path
from string import Template
from typing import Any

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient


def _expand_environment(value: Any) -> Any:
    if isinstance(value, str):
        return Template(value).substitute(os.environ)
    if isinstance(value, list):
        return [_expand_environment(item) for item in value]
    if isinstance(value, dict):
        return {key: _expand_environment(item) for key, item in value.items()}
    return value


async def load_mcp_tools(config_path: Path | str) -> list[BaseTool]:
    with Path(config_path).open("rb") as config_file:
        config = tomllib.load(config_file)
    servers = _expand_environment(config.get("servers", {}))
    if not isinstance(servers, dict):
        raise ValueError("MCP configuration must define a [servers] table")
    if not servers:
        return []

    client = MultiServerMCPClient(servers)
    return await client.get_tools()
