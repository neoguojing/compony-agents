from collections.abc import Callable, Mapping, Sequence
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
from compony_agents.agents.mcp import create_mcp_proxy_tool, load_mcp_server_config
from compony_agents.agents.memory import create_memory_tools
from compony_agents.agents.registry import load_agent
from compony_agents.agents.runtime import create_domain_subagents
from compony_agents.domains.registry import (
    create_module_tools,
    create_module_workflow_subagents,
)
from compony_agents.platform.persistence import get_postgres_resources
from compony_agents.platform.registry import (
    ModuleManifest,
    discover_modules,
)
from compony_agents.platform.tasks.store import PostgresTaskStore
from compony_agents.platform.tasks.tools import create_task_tools
from compony_agents.settings import get_settings

MAIN_AGENT_PROMPT = """\
You are the general-purpose main agent and supervisor for a multi-domain agent platform.
Understand the user's goal, decide which configured domain specialists can help, and delegate
domain-specific work to them. Give each specialist a clear, bounded task and only the context it
needs. Delegate independent work in parallel when useful. Reconcile specialist results, resolve
inconsistencies, and return one direct, useful answer. Do not invent specialist findings or claim
that a delegated task succeeded unless its result confirms it. If no configured specialist fits,
handle general questions yourself or explain the limitation.
"""


def _configured_modules(settings: Any) -> list[ModuleManifest]:
    module_dir = getattr(settings, "module_config_dir", None)
    if module_dir is None:
        return []
    return discover_modules(module_dir, getattr(settings, "enabled_modules", "*"))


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
    modules = _configured_modules(settings)
    module_domains = [module.agent_domain for module in modules if module.agent_domain]
    configured_domain = getattr(settings, "agui_agent_domain", None)
    if domain is not None:
        selected_domain = domain
    elif configured_domain in module_domains or not module_domains:
        selected_domain = configured_domain or ""
    else:
        selected_domain = module_domains[0]
    if module_domains and selected_domain not in module_domains:
        raise LookupError(f"Domain {selected_domain!r} is not enabled in the module registry.")
    load_agent(config_dir or settings.agent_config_dir, selected_domain)
    system_prompt = MAIN_AGENT_PROMPT + (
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
    if resources is not None and any(module.background_workflows for module in modules):
        system_prompt += (
            "\nFor long-running work, submit an enabled workflow with submit_background_task "
            "and report its task id; use get_background_task to check its status rather than "
            "claiming completion while it is queued or running."
        )
    agent_store = (
        store
        if store is not None
        else resources.store
        if resources is not None
        else InMemoryStore()
    )
    selected_domain_tools: dict[str, list[BaseTool | Callable | dict[str, Any]]] = {
        domain_name: list(domain_tool_list)
        for domain_name, domain_tool_list in (domain_tools or {}).items()
    }
    for module in modules:
        if not module.agent_domain:
            continue
        module_tool_list = selected_domain_tools.setdefault(module.agent_domain, [])
        module_tool_list.extend(create_module_tools(module))
        if module.memory_enabled:
            module_tool_list.extend(create_memory_tools(module.id))
        for server_name, allowed_tools in module.mcp_tools.items():
            module_tool_list.append(
                create_mcp_proxy_tool(
                    server_name,
                    load_mcp_server_config(server_name),
                    allowed_tools,
                )
            )
    workflow_subagents_by_domain: dict[str, list[CompiledSubAgent]] = {}
    for module in modules:
        if not module.workflows:
            continue
        if not module.agent_domain:
            raise ValueError(f"Module {module.id!r} requires an agent domain for its workflows.")
        workflow_subagents_by_domain[module.agent_domain] = create_module_workflow_subagents(
            module.id,
            module.workflows,
            model=model,
            checkpointer=(
                checkpointer or (resources.checkpointer if resources is not None else None)
            ),
        )

    subagents = [
        *create_domain_subagents(
            config_dir=config_dir,
            tools_by_domain=selected_domain_tools,
            subagents_by_domain=workflow_subagents_by_domain,
            enabled_domains=module_domains if modules else None,
        ),
        *(additional_subagents or []),
    ]
    names = [subagent["name"] for subagent in subagents]
    if len(names) != len(set(names)):
        raise ValueError("Subagent names must be unique.")

    task_tools: list[BaseTool] = []
    if resources is not None and modules:
        task_tools = create_task_tools(
            PostgresTaskStore(resources.pool),
            modules,
            max_attempts=getattr(settings, "async_task_max_attempts", 3),
        )
    return create_deep_agent(
        model=model,
        tools=[*(tools or []), *task_tools],
        system_prompt=system_prompt,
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
    return LangGraphAgent(name="main_agent", graph=graph)
