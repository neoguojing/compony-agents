"""Resume business declaration — one file describing every capability surface.

Adding a business means: create ``subagents/<biz>/`` (code + agent.md + skills +
mcp/), implement this module's surface, and register it in
``subagents/registry.py.BUSINESSES``. The supervisor and the protocol/mcp servers
read everything from here; there is no separate manifest layer.
"""

import sys
from typing import Any

from deepagents import AsyncSubAgent, CompiledSubAgent
from langchain_core.language_models import BaseChatModel
from langgraph.types import Checkpointer

from compony_agents.agents.mcp import create_mcp_proxy_tool
from compony_agents.agents.memory import create_memory_tools
from compony_agents.subagents import backends, spec
from compony_agents.subagents.resume import config
from compony_agents.subagents.resume.agent import create_resume_subagents
from compony_agents.subagents.resume.tasks import create_resume_task_handlers
from compony_agents.subagents.spec import SubagentSpec

NAME = config.NAME
DESCRIPTION = "Resume intake, parsing, search, and candidate management."

# Prompt/skills discovery: agent.md + skills/ live in this business directory.
MEMORY_ENABLED = True

# THE business declaration (docs/business-model.md A1/A4): one entry per capability,
# each stating how it executes. This business registers only async capabilities;
# WORKFLOW_SUBAGENTS / ASYNC_ASSISTANTS below are derived views, never hand-edited.
SUBAGENTS: list[SubagentSpec] = [
    SubagentSpec(
        name="resume_parser",
        description="Parse one resume PDF into a validated candidate record.",
        mode="workflow",  # deterministic DAG: extract → validate → guard → store
        background=True,
        graph_id="resume.pdf_parse",
        async_name="resume-async-pdf-parse",
        async_description="Parse one resume PDF in the background and store the candidate.",
    ),
    SubagentSpec(
        name="resume_batch_parser",
        description="Batch-parse resume PDFs with bounded concurrent fan-out.",
        # Declared workflow, not dynamic: today this is a hand-compiled Send fan-out
        # (agents/dynamic.py). P2 replaces it with deepagents native dynamic subagents
        # (interpreter-dispatched task()) per docs/business-model.md, and only then
        # flips to mode="dynamic" — a declaration must describe what actually runs.
        mode="workflow",
        background=True,
        graph_id="resume.batch_parse",
        async_name="resume-async-batch-parse",
        async_description="Batch-parse resume PDFs in the background with per-item results.",
    ),
]

# graph_id -> subagent name for the compiled sync graphs nested in the domain agent.
WORKFLOW_SUBAGENTS: dict[str, str] = spec.workflow_map(NAME, SUBAGENTS)
# Background declarations; the carrier is resolved by subagents.backends, so this
# business does not know (or care) that the default carrier is the protocol server.
ASYNC_ASSISTANTS: list[dict[str, str]] = spec.async_assistants(NAME, SUBAGENTS)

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
    """MCP connection declaration (``RESUME_MCP_URL`` env namespace; no config file)."""
    return {
        "transport": "streamable_http",
        "url": config.mcp_url(settings),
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
    if spec.is_async_business(sys.modules[__name__]):
        return []
    return create_resume_subagents(model=model, checkpointer=checkpointer)


def task_handlers(
    model: BaseChatModel,
    checkpointer: Checkpointer | None,
) -> dict[str, Any]:
    """Assistant-id -> async handler, served by this business's protocol server."""
    return create_resume_task_handlers(model, checkpointer)


def async_subagents(settings: Any) -> list[AsyncSubAgent]:
    """AsyncSubAgent specs consumed by the supervisor (deepagents native form).

    Thin delegation: which carrier runs the work, and at which endpoint, is the
    platform's answer (``subagents.backends``), not this business's.
    """
    return backends.build_async_subagents(sys.modules[__name__], settings)  # type: ignore[return-value]


def build_mcp_server() -> Any:
    from compony_agents.subagents.resume.mcp.server import build_server

    return build_server()
