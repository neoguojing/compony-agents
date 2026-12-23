import pytest

from compony_agents.agents.mcp import load_mcp_tools
from compony_agents.mcp_server import invoke_agent, list_agents


@pytest.mark.asyncio
async def test_load_mcp_tools_returns_empty_for_no_servers(tmp_path) -> None:
    config_path = tmp_path / "servers.toml"
    config_path.write_text("[servers]\n", encoding="utf-8")

    assert await load_mcp_tools(config_path) == []


def test_mcp_list_agents_exposes_configured_domains() -> None:
    assert any(agent["domain"] == "customer_support" for agent in list_agents())


def test_mcp_invoke_agent_rejects_blank_message() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        invoke_agent("customer_support", " ")
