from collections.abc import Callable, Mapping, Sequence
import logging
from pathlib import Path
from typing import Any

from ag_ui_langgraph import LangGraphAgent
from deepagents import AsyncSubAgent, CompiledSubAgent, SubAgent, create_deep_agent
from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.tools import BaseTool
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.store.memory import InMemoryStore
from langgraph.types import Checkpointer

from compony_agents.agents.guardrails import supervisor_limits
from compony_agents.agents.registry import load_agent
from compony_agents.agents.runtime import create_domain_subagents
from compony_agents.persistence import get_postgres_resources
from compony_agents.settings import get_settings
from compony_agents.subagents import spec as subagent_spec
from compony_agents.subagents.registry import (
    enabled_businesses,
    synchronous_businesses,
    validate_business_services,
)

logger = logging.getLogger(__name__)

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
    additional_subagents: Sequence[SubAgent | CompiledSubAgent | AsyncSubAgent] | None = None,
    middleware: Sequence[AgentMiddleware] | None = None,
    checkpointer: Checkpointer | None = None,
    store: Any | None = None,
) -> CompiledStateGraph:
    settings = get_settings()
    businesses = enabled_businesses(settings)
    validate_business_services(businesses, settings)
    sync_businesses = synchronous_businesses(businesses)
    business_domains = [business.NAME for business in sync_businesses]
    async_business_domains = {business.NAME for business in businesses} - set(business_domains)
    configured_domain = getattr(settings, "agui_agent_domain", "") or ""
    if configured_domain in async_business_domains:
        logger.warning(
            "Ignoring AGUI_AGENT_DOMAIN=%r because it is registered as async-only; "
            "AGUI_AGENT_DOMAIN only selects synchronous business domains.",
            configured_domain,
        )
        configured_domain = ""
    if domain is not None:
        selected_domain = domain
    elif configured_domain and (configured_domain in business_domains or not business_domains):
        selected_domain = configured_domain
    elif len(business_domains) == 1:
        # The only enabled business is the only possible starting point.
        selected_domain = business_domains[0]
    else:
        # No preferred domain: with several businesses the supervisor routes on each
        # business's own DESCRIPTION instead of quietly favouring one of them.
        # AGUI_AGENT_DOMAIN is the lever that restores a preference.
        selected_domain = ""
    if businesses and selected_domain and selected_domain not in business_domains:
        raise LookupError(f"Domain {selected_domain!r} is not an enabled synchronous business.")
    system_prompt = MAIN_AGENT_PROMPT
    if selected_domain:
        load_agent(config_dir or settings.agent_config_dir, selected_domain)
        system_prompt += (
            f"\nUse the `{selected_domain}` specialist as a starting point when relevant; "
            "other configured specialists remain available."
        )
    chat_kwargs: dict[str, object] = {}
    if getattr(settings, "model_disable_thinking", True):
        chat_kwargs["extra_body"] = {"think": False}
    model = ChatOpenAI(
        model=settings.openai_model,
        api_key=settings.litellm_master_key,
        base_url=settings.openai_base_url,
        **chat_kwargs,
    )
    database_url = getattr(settings, "database_url", "")
    resources = get_postgres_resources(database_url) if database_url else None
    agent_store = (
        store
        if store is not None
        else resources.store
        if resources is not None
        else InMemoryStore()
    )

    # Async subagents: each business's background graphs run on its own protocol
    # server instance (deepagents AsyncSubAgent dict specs).
    async_specs: list[AsyncSubAgent] = []
    for business in businesses:
        async_specs.extend(business.async_subagents(settings))
    if async_specs:
        system_prompt += (
            "\nFor long-running work, start an async subagent with start_async_task and "
            "report its task id; poll with check_async_task instead of claiming completion "
            "while the task is queued or running."
        )

    # Sync subagents: business domain agents (deepagents) with their own tools and
    # nested LangGraph workflow subagents (batch fan-out happens inside).
    selected_domain_tools: dict[str, list[BaseTool | Callable | dict[str, Any]]] = {
        domain_name: list(domain_tool_list)
        for domain_name, domain_tool_list in (domain_tools or {}).items()
    }
    workflow_subagents_by_domain: dict[str, list[CompiledSubAgent]] = {}
    for business in sync_businesses:
        selected_domain_tools.setdefault(business.NAME, []).extend(business.tools(settings))
        built = business.workflow_subagents(
            model,
            checkpointer=(
                checkpointer or (resources.checkpointer if resources is not None else None)
            ),
        )
        workflow_subagents_by_domain[business.NAME] = built
        # The business may not promise graphs it does not build (or build graphs it
        # never declared): with several businesses this drift is invisible in the UI.
        subagent_spec.validate_sync_graphs(business, {item["name"] for item in built})

    subagents: list[SubAgent | CompiledSubAgent | AsyncSubAgent] = [
        *create_domain_subagents(
            config_dir=config_dir,
            tools_by_domain=selected_domain_tools,
            subagents_by_domain=workflow_subagents_by_domain,
            enabled_domains=business_domains if businesses else None,
        ),
        *(additional_subagents or []),
        *async_specs,
    ]
    names = [subagent["name"] for subagent in subagents]
    if len(names) != len(set(names)):
        raise ValueError("Subagent names must be unique.")

    return create_deep_agent(
        model=model,
        tools=[*(tools or [])],
        # system_prompt=system_prompt,
        subagents=subagents,
        middleware=[*supervisor_limits(settings), *(middleware or [])],
        checkpointer=(
            checkpointer
            if checkpointer is not None
            else resources.checkpointer
            if resources is not None
            else InMemorySaver()
        ),
        store=agent_store,
        name="main_agent",
    )


def create_agui_agent(
    *,
    domain: str | None = None,
    config_dir: Path | None = None,
    tools: Sequence[BaseTool | Callable | dict[str, Any]] | None = None,
    domain_tools: Mapping[str, Sequence[BaseTool | Callable | dict[str, Any]]] | None = None,
    additional_subagents: Sequence[SubAgent | CompiledSubAgent | AsyncSubAgent] | None = None,
    checkpointer: Checkpointer | None = None,
    store: Any | None = None,
) -> LangGraphAgent:
    graph = create_main_graph(
        domain=domain,
        config_dir=config_dir,
        tools=tools,
        domain_tools=domain_tools,
        additional_subagents=additional_subagents,
        checkpointer=checkpointer,
        store=store,
    )
    # Nested domain graphs share one recursion budget; raise the default 25.
    recursion_limit = int(getattr(get_settings(), "agent_recursion_limit", 60))
    return LangGraphAgent(
        name="main_agent",
        graph=graph,
        config={"recursion_limit": recursion_limit},
    )
