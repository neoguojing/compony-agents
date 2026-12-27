from types import SimpleNamespace

import pytest
from fastmcp import FastMCP
from langchain_core.messages import ToolCall

import compony_agents.agents.mcp as mcp_module
import compony_agents.subagents.business as business_contract
from compony_agents.agents.mcp import extract_mcp_tools, load_mcp_tools_sync
from compony_agents.settings import Settings
from compony_agents.subagents.resume.business import ResumeBusiness

VALID_CONNECTION = {
    "mcpServers": {
        "resume": {
            "url": "http://litellm.test:4000/resume_mcp/mcp",
            "headers": {"x-litellm-api-key": "Bearer test-key"},
        }
    }
}


def _server() -> FastMCP:
    server = FastMCP("resume-test")

    @server.tool()
    def create_resume(resume: dict) -> dict:
        """Create a resume."""
        return {"id": "resume-123", "full_name": resume.get("full_name")}

    @server.tool()
    def search_resumes(query: str = "") -> list[dict]:
        """Search resumes."""
        return [{"id": "1", "query": query}]

    @server.tool()
    def delete_resume(resume_id: str) -> dict:
        """Delete a resume."""
        return {"id": resume_id, "status": "deleted"}

    return server


def test_resume_business_declares_its_mcp_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    url = VALID_CONNECTION["mcpServers"]["resume"]["url"]
    monkeypatch.setenv("RESUME_MCP_URL", url)
    settings = Settings(_env_file=None, litellm_master_key="test-key")

    config = ResumeBusiness().mcp_connection(settings)

    assert config == VALID_CONNECTION


def test_resume_tools_include_adapter_tools_with_allowlist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = VALID_CONNECTION["mcpServers"]["resume"]["url"]
    monkeypatch.setenv("RESUME_MCP_URL", url)
    settings = Settings(_env_file=None, litellm_master_key="test-key")
    received: dict[str, object] = {}

    def fake_load(connection: dict, allowed_tools: list[str]) -> list:
        received["connection"] = connection
        received["allowed_tools"] = allowed_tools
        return [SimpleNamespace(name="search_resumes"), SimpleNamespace(name="create_resume")]

    monkeypatch.setattr(business_contract, "load_mcp_tools_sync", fake_load)

    tools = ResumeBusiness().tools(settings)

    names = {getattr(tool, "name", "") for tool in tools}
    assert "resume_remember_memory" in names
    assert "search_resumes" in names
    assert "create_resume" in names
    assert received["connection"] == VALID_CONNECTION
    assert received["allowed_tools"] == list(ResumeBusiness.mcp_tools)


def test_load_mcp_tools_passes_connection_to_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class FakeAdapter:
        def __init__(self, target: object) -> None:
            captured["target"] = target

        async def __aenter__(self) -> "FakeAdapter":
            return self

        async def __aexit__(self, *_exc_info: object) -> None:
            return None

        async def list_tools(self) -> list[SimpleNamespace]:
            return [SimpleNamespace(name="search_resumes")]

    monkeypatch.setattr(mcp_module, "MCPAdapter", FakeAdapter)

    tools = load_mcp_tools_sync(VALID_CONNECTION, ["search_resumes"])

    assert [tool.name for tool in tools] == ["search_resumes"]
    assert captured["target"] == VALID_CONNECTION


@pytest.mark.asyncio
async def test_adapted_tools_remain_callable_after_adapter_context_exits() -> None:
    # MCPAdapter.list_tools() returns tools that hold the FastMCP client; each
    # invocation re-enters the client on its own, so the adapter context used for
    # discovery does not have to stay open around tool calls.
    tools = await extract_mcp_tools(_server(), ["search_resumes", "create_resume"])

    assert [tool.name for tool in tools] == ["search_resumes", "create_resume"]
    message = await tools[1].ainvoke(
        ToolCall(
            name="create_resume",
            args={"resume": {"full_name": "Ada"}},
            id="call-1",
            type="tool_call",
        )
    )
    assert message.status == "success"
    assert message.artifact["structured_content"] == {"id": "resume-123", "full_name": "Ada"}


@pytest.mark.asyncio
async def test_load_mcp_tools_rejects_empty_or_unknown_allowlist() -> None:
    server = _server()

    with pytest.raises(ValueError, match="allowlist is required"):
        await extract_mcp_tools(server, [])

    with pytest.raises(ValueError, match="did not expose allowlisted"):
        await extract_mcp_tools(server, ["drop_database"])
