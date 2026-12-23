from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from ag_ui_langgraph import LangGraphAgent, RunGuidanceAgentMixin, RunGuidanceMiddleware
from deepagents import create_deep_agent
from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.tools import BaseTool
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Checkpointer

from compony_agents.agents.registry import load_agent
from compony_agents.agents.runtime import create_domain_subagents
from compony_agents.settings import get_settings


class OpenBotAgent(RunGuidanceAgentMixin, LangGraphAgent):
    """LangGraph agent adapter with AG-UI OpenBot run-guidance support."""


MAIN_AGENT_PROMPT = """\
You are the general-purpose main agent and supervisor for a multi-domain agent platform.
Understand the user's goal, decide which configured domain specialists can help, and delegate
domain-specific work to them. Give each specialist a clear, bounded task and only the context it
needs. Delegate independent work in parallel when useful. Reconcile specialist results, resolve
inconsistencies, and return one direct, useful answer. Do not invent specialist findings or claim
that a delegated task succeeded unless its result confirms it. If no configured specialist fits,
handle general questions yourself or explain the limitation.
"""


def create_main_graph(
    *,
    domain: str | None = None,
    config_dir: Path | None = None,
    tools: Sequence[BaseTool | Callable | dict[str, Any]] | None = None,
    domain_tools: Mapping[str, Sequence[BaseTool | Callable | dict[str, Any]]] | None = None,
    middleware: Sequence[AgentMiddleware] | None = None,
    checkpointer: Checkpointer | None = None,
) -> CompiledStateGraph:
    settings = get_settings()
    selected_domain = domain or settings.agui_agent_domain
    load_agent(config_dir or settings.agent_config_dir, selected_domain)
    system_prompt = MAIN_AGENT_PROMPT + (
        f"\nUse the `{selected_domain}` specialist as a starting point when relevant; "
        "other configured specialists remain available."
    )
    model = ChatOpenAI(
        model=settings.openai_model,
        api_key=settings.litellm_master_key,
        base_url=settings.openai_base_url,
    )
    return create_deep_agent(
        model=model,
        tools=tools,
        system_prompt=system_prompt,
        subagents=create_domain_subagents(config_dir=config_dir, tools_by_domain=domain_tools),
        middleware=[RunGuidanceMiddleware(), *(middleware or [])],
        checkpointer=checkpointer if checkpointer is not None else InMemorySaver(),
        name="main_agent",
    )


def create_openbot_agent(
    *,
    domain: str | None = None,
    config_dir: Path | None = None,
    tools: Sequence[BaseTool | Callable | dict[str, Any]] | None = None,
    domain_tools: Mapping[str, Sequence[BaseTool | Callable | dict[str, Any]]] | None = None,
    checkpointer: Checkpointer | None = None,
) -> OpenBotAgent:
    graph = create_main_graph(
        domain=domain,
        config_dir=config_dir,
        tools=tools,
        domain_tools=domain_tools,
        checkpointer=checkpointer,
    )
    return OpenBotAgent(name="main_agent", graph=graph)
