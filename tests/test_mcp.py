import pytest

from compony_agents.agents.mcp import create_mcp_proxy_tool
from compony_agents.settings import Settings
from compony_agents.subagents.resume import business

VALID_CONFIG = {
    "transport": "streamable_http",
    "url": "http://litellm.test:4000/resume_mcp/mcp",
    "headers": {"x-litellm-api-key": "Bearer test-key"},
}


def test_resume_business_declares_its_mcp_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RESUME_MCP_URL", VALID_CONFIG["url"])
    settings = Settings(_env_file=None, litellm_master_key="test-key")

    config = business.mcp_connection(settings)

    assert config == VALID_CONFIG


def test_resume_tools_include_mcp_proxy_with_allowlist(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RESUME_MCP_URL", VALID_CONFIG["url"])
    settings = Settings(_env_file=None, litellm_master_key="test-key")

    tools = business.tools(settings)

    proxy = next(t for t in tools if getattr(t, "name", "") == "resume_mcp")
    assert "search_resumes" in proxy.description
    # memory tools accompany when MEMORY_ENABLED
    assert any(getattr(t, "name", "") == "resume_remember_memory" for t in tools)


def test_proxy_tool_rejects_unknown_server_config() -> None:
    with pytest.raises(ValueError, match="streamable_http"):
        create_mcp_proxy_tool("resume", {"transport": "stdio", "url": "x"}, ["t"])
    with pytest.raises(ValueError, match="allowlisted"):
        create_mcp_proxy_tool("resume", VALID_CONFIG, [])


@pytest.mark.asyncio
async def test_proxy_tool_blocks_disallowed_tool_names() -> None:
    proxy = create_mcp_proxy_tool("resume", VALID_CONFIG, ["search_resumes"])

    # handle_tool_error converts the ToolException into an error string result
    # instead of raising through the agent run.
    result = await proxy.ainvoke(
        {"tool_name": "drop_database", "arguments": {}},
    )
    assert "not allowed" in str(result)
