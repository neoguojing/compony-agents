from collections.abc import Callable, Sequence
from typing import Any

from ag_ui_langgraph import LangGraphAgent
from deepagents import create_deep_agent
from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.tools import BaseTool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.store.memory import InMemoryStore
from langgraph.types import Checkpointer

from compony_agents.middleware import LoggingMiddleware
from compony_agents.model import create_chat_model
from compony_agents.persistence import get_postgres_resources
from compony_agents.settings import get_settings
from compony_agents.subagents.registry import get_registry

MAIN_AGENT_PROMPT = """\
You are the general-purpose main agent and supervisor for a multi-business agent platform.
Understand the user's goal, decide which configured business specialists can help, and delegate
business-specific work to them. Give each specialist a clear, bounded task and only the context it
needs. Delegate independent work in parallel when useful. Reconcile specialist results, resolve
inconsistencies, and return one direct, useful answer. Do not invent specialist findings or claim
that a delegated task succeeded unless its result confirms it. If no configured specialist fits,
handle general questions yourself or explain the limitation.
"""


def create_main_graph(
    *,
    tools: Sequence[BaseTool | Callable | dict[str, Any]] | None = None,
    middleware: Sequence[AgentMiddleware] | None = None,
    checkpointer: Checkpointer | None = None,
    store: Any | None = None,
) -> CompiledStateGraph:
    settings = get_settings()
    model = create_chat_model(settings)
    database_url = settings.database_url
    resources = get_postgres_resources(database_url) if database_url else None
    agent_store = (
        store
        if store is not None
        else resources.store
        if resources is not None
        else InMemoryStore()
    )
    if checkpointer is not None:
        active_checkpointer = checkpointer
    elif resources is not None:
        active_checkpointer = resources.checkpointer
    else:
        active_checkpointer = InMemorySaver()
    subagents = get_registry().assemble_supervisor(
        settings,
        model,
        checkpointer=active_checkpointer,
    )

    return create_deep_agent(
        model=model,
        tools=[*(tools or [])],
        # system_prompt=MAIN_AGENT_PROMPT,
        subagents=subagents,
        middleware=[*(middleware or []), LoggingMiddleware()],
        checkpointer=active_checkpointer,
        store=agent_store,
        name="main_agent",
    )


def create_agui_agent(
    *,
    tools: Sequence[BaseTool | Callable | dict[str, Any]] | None = None,
    checkpointer: Checkpointer | None = None,
    store: Any | None = None,
) -> LangGraphAgent:
    graph = create_main_graph(
        tools=tools,
        checkpointer=checkpointer,
        store=store,
    )
    # Nested graphs share one recursion budget; raise the default 25.
    return LangGraphAgent(
        name="main_agent",
        graph=graph,
        config={"recursion_limit": get_settings().agent_recursion_limit},
    )
