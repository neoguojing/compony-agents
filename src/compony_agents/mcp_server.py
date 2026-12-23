import os
from typing import Any

from mcp.server.fastmcp import FastMCP

from compony_agents.agents.registry import discover_agents
from compony_agents.agents.runtime import invoke_domain_agent
from compony_agents.settings import get_settings

mcp = FastMCP(
    "Compony Agents",
    host=os.getenv("MCP_HOST", "0.0.0.0"),
    port=int(os.getenv("MCP_PORT", "8001")),
    stateless_http=True,
)


@mcp.tool()
def list_agents() -> list[dict[str, Any]]:
    """List configured business-domain agents and their skills and subagents."""
    agents = discover_agents(get_settings().agent_config_dir)
    return [
        {
            "domain": agent.domain,
            "subagents": list(agent.subagents),
            "skills": list(agent.skills),
        }
        for agent in agents
    ]


@mcp.tool()
def invoke_agent(domain: str, message: str) -> dict[str, str]:
    """Invoke a configured domain agent with a user message."""
    if not message.strip():
        raise ValueError("message must not be empty")

    result = invoke_domain_agent(domain, message)
    messages = result.get("messages", [])
    response = messages[-1].content if messages else ""
    return {"domain": domain, "response": str(response)}


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
