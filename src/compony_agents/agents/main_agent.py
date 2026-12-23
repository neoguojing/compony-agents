from collections.abc import Callable, Sequence
from typing import Any

from ag_ui_langgraph import LangGraphAgent, RunGuidanceAgentMixin, RunGuidanceMiddleware
from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.tools import BaseTool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Checkpointer

from compony_agents.agents.runtime import create_domain_agent
from compony_agents.settings import get_settings


class OpenBotAgent(RunGuidanceAgentMixin, LangGraphAgent):
    """LangGraph agent adapter with AG-UI OpenBot run-guidance support."""


def create_main_graph(
    *,
    domain: str | None = None,
    tools: Sequence[BaseTool | Callable | dict[str, Any]] | None = None,
    middleware: Sequence[AgentMiddleware] | None = None,
    checkpointer: Checkpointer | None = None,
) -> CompiledStateGraph:
    settings = get_settings()
    return create_domain_agent(
        domain or settings.agui_agent_domain,
        tools=tools,
        middleware=[RunGuidanceMiddleware(), *(middleware or [])],
        checkpointer=checkpointer if checkpointer is not None else InMemorySaver(),
    )


def create_openbot_agent(
    *,
    domain: str | None = None,
    tools: Sequence[BaseTool | Callable | dict[str, Any]] | None = None,
    checkpointer: Checkpointer | None = None,
) -> OpenBotAgent:
    selected_domain = domain or get_settings().agui_agent_domain
    graph = create_main_graph(domain=selected_domain, tools=tools, checkpointer=checkpointer)
    return OpenBotAgent(name=selected_domain, graph=graph)
