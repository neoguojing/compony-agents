"""Resume business declaration — one file describing every capability surface.

Adding a business means: create ``subagents/<biz>/`` (code + agent.md + skills +
mcp/), implement this module's surface, and register it in
``subagents/registry.py.BUSINESSES``. The supervisor and the protocol/mcp servers
read everything from here; there is no separate manifest layer.
"""

from typing import Any

from deepagents import AsyncSubAgent, CompiledSubAgent
from langchain_core.language_models import BaseChatModel
from langgraph.types import Checkpointer

from compony_agents.agents.mcp import create_mcp_proxy_tool
from compony_agents.agents.memory import create_memory_tools
from compony_agents.subagents.resume.agent import create_resume_subagents
from compony_agents.subagents.resume.tasks import create_resume_task_handlers

NAME = "resume"
DESCRIPTION = "Resume intake, parsing, search, and candidate management."

# Prompt/skills discovery: agent.md + skills/ live in this business directory.
MEMORY_ENABLED = True

# Sync workflow graphs mounted inside the resume domain agent (LangGraph compiled).
WORKFLOW_SUBAGENTS: dict[str, str] = {
    "resume.pdf_parse": "resume_parser",
    "resume.batch_parse": "resume_batch_parser",
}

# Async assistants hosted on THIS business's dedicated protocol server instance.
# graph_id == workflow id; the protocol server registers the same handlers.
ASYNC_ASSISTANTS: list[dict[str, str]] = [
    {
        "name": "resume-async-pdf-parse",
        "description": "Parse one resume PDF in the background and store the candidate.",
        "graph_id": "resume.pdf_parse",
    },
    {
        "name": "resume-async-batch-parse",
        "description": "Batch-parse resume PDFs in the background with per-item results.",
        "graph_id": "resume.batch_parse",
    },
]

# MCP: the business's own standalone MCP server (independent compose service),
# fronted by LiteLLM; the domain agent only sees the allowlisted tool names.
MCP_SERVER = "resume"
MCP_TOOLS = [
    "create_resume",
    "get_resume",
    "search_resumes",
    "update_resume",
    "delete_resume",
]


def mcp_connection(settings: Any) -> dict[str, Any]:
    """MCP connection declaration (typed settings resolve env vars; no config file)."""
    return {
        "transport": "streamable_http",
        "url": getattr(settings, "resume_mcp_url", ""),
        "headers": {"x-litellm-api-key": f"Bearer {getattr(settings, 'litellm_master_key', '')}"},
    }


def tools(settings: Any) -> list[Any]:
    """Tools owned by the resume domain agent (never exposed to the supervisor)."""
    declared: list[Any] = []
    if MEMORY_ENABLED:
        declared.extend(create_memory_tools(NAME))
    declared.append(create_mcp_proxy_tool(MCP_SERVER, mcp_connection(settings), MCP_TOOLS))
    return declared


def workflow_subagents(
    model: BaseChatModel,
    *,
    checkpointer: Checkpointer | None = None,
) -> list[CompiledSubAgent]:
    return create_resume_subagents(model=model, checkpointer=checkpointer)


def task_handlers(
    model: BaseChatModel,
    checkpointer: Checkpointer | None,
) -> dict[str, Any]:
    """Assistant-id -> async handler, served by this business's protocol server."""
    return create_resume_task_handlers(model, checkpointer)


def async_subagents(settings: Any) -> list[AsyncSubAgent]:
    """AsyncSubAgent specs consumed by the supervisor (deepagents native form)."""
    url = getattr(settings, "agent_protocol_url", "") or ""
    specs: list[AsyncSubAgent] = []
    for assistant in ASYNC_ASSISTANTS:
        spec: dict[str, Any] = {
            "name": assistant["name"],
            "description": assistant["description"],
            "graph_id": assistant["graph_id"],
        }
        if url:
            spec["url"] = url
        api_key = getattr(settings, "protocol_api_key", "") or ""
        if api_key:
            spec["headers"] = {"Authorization": f"Bearer {api_key}"}
        specs.append(spec)  # type: ignore[arg-type]
    return specs


def build_mcp_server() -> Any:
    from compony_agents.subagents.resume.mcp.server import build_server

    return build_server()
