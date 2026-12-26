from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from deepagents import CompiledSubAgent, SubAgent, create_deep_agent
from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.runnables import Runnable, RunnableConfig, RunnableLambda
from langchain_core.tools import BaseTool
from langchain_openai import ChatOpenAI
from langgraph.types import Checkpointer

from compony_agents.agents.guardrails import domain_agent_limits
from compony_agents.agents.registry import AgentDefinition, discover_agents, load_agent
from compony_agents.settings import get_settings


def _load_agent_files(
    definition: AgentDefinition,
    domain: str,
    memory_dir: Path,
) -> dict[str, dict[str, str]]:
    files = {
        f"/skills/{skill}/SKILL.md": {
            "content": (definition.directory / "skills" / skill / "SKILL.md").read_text(
                encoding="utf-8"
            ),
            "encoding": "utf-8",
        }
        for skill in definition.skills
    }
    memory_file = memory_dir / domain / "AGENTS.md"
    if memory_file.is_file():
        files["/memory/AGENTS.md"] = {
            "content": memory_file.read_text(encoding="utf-8"),
            "encoding": "utf-8",
        }
    return files


def _with_agent_files(agent: Runnable, files: dict[str, dict[str, str]]) -> Runnable:
    def invoke(state: dict[str, Any], config: RunnableConfig | None = None) -> dict[str, Any]:
        existing_files = state.get("files", {})
        enriched_state = {**state, "files": {**existing_files, **files}}
        return agent.invoke(enriched_state, config=config)

    async def ainvoke(
        state: dict[str, Any], config: RunnableConfig | None = None
    ) -> dict[str, Any]:
        # The supervisor propagates its own (async) checkpointer through the
        # config; without this coroutine the RunnableLambda falls back to the
        # sync branch, and SyncPregelLoop hits NotImplementedError on an
        # async-only checkpointer (aget-style savers without sync get_tuple).
        existing_files = state.get("files", {})
        enriched_state = {**state, "files": {**existing_files, **files}}
        return await agent.ainvoke(enriched_state, config=config)

    return RunnableLambda(func=invoke, afunc=ainvoke)


def create_domain_agent(
    domain: str,
    *,
    config_dir: Path | None = None,
    tools: Sequence[BaseTool | Callable | dict[str, Any]] | None = None,
    additional_subagents: Sequence[SubAgent | CompiledSubAgent] | None = None,
    middleware: Sequence[AgentMiddleware] | None = None,
    checkpointer: Checkpointer | None = None,
):
    settings = get_settings()
    definition = load_agent(config_dir or settings.agent_config_dir, domain)
    chat_kwargs: dict[str, object] = {}
    if getattr(settings, "model_disable_thinking", True):
        chat_kwargs["extra_body"] = {"think": False}
    model = ChatOpenAI(
        model=settings.openai_model,
        api_key=settings.litellm_master_key,
        base_url=settings.openai_base_url,
        **chat_kwargs,
    )
    subagents: list[SubAgent | CompiledSubAgent] = []
    for instruction_file in sorted(definition.directory.glob("subagents/*/agent.md")):
        name = instruction_file.parent.name
        subagents.append(
            {
                "name": name,
                "description": f"Delegate relevant tasks to the {name} specialist.",
                "system_prompt": instruction_file.read_text(encoding="utf-8"),
            }
        )
    subagents.extend(additional_subagents or [])

    skills = [f"/skills/{name}/" for name in definition.skills]
    memory_file = settings.agent_memory_dir / domain / "AGENTS.md"
    memory = ["/memory/AGENTS.md"] if memory_file.is_file() else None
    # Cap each MCP proxy tool the domain agent owns; the search/CRUD hammering
    # that used to exhaust the shared recursion budget now stops at this limit.
    mcp_run_limit = int(getattr(settings, "mcp_tool_run_limit", 3) or 0)
    tool_names = [
        name for t in tools or [] if (name := getattr(t, "name", "")) and name.endswith("_mcp")
    ]
    per_tool = dict.fromkeys(tool_names, mcp_run_limit) if mcp_run_limit else None
    return create_deep_agent(
        model=model,
        tools=tools,
        system_prompt=definition.instructions,
        subagents=subagents,
        skills=skills,
        memory=memory,
        middleware=[*domain_agent_limits(settings, per_tool), *(middleware or [])],
        checkpointer=checkpointer,
    )


def create_domain_subagents(
    *,
    config_dir: Path | None = None,
    tools_by_domain: Mapping[str, Sequence[BaseTool | Callable | dict[str, Any]]] | None = None,
    subagents_by_domain: Mapping[str, Sequence[SubAgent | CompiledSubAgent]] | None = None,
    enabled_domains: Sequence[str] | None = None,
) -> list[CompiledSubAgent]:
    """Build isolated, dynamically discovered domain agents for a supervisor."""
    settings = get_settings()
    root = config_dir or settings.agent_config_dir
    definitions = discover_agents(root)
    configured_domains = {definition.domain for definition in definitions}
    if enabled_domains is not None:
        selected_domains = set(enabled_domains)
        missing_domains = selected_domains - configured_domains
        if missing_domains:
            raise LookupError(
                f"No agent configuration found for enabled domain(s): "
                f"{', '.join(sorted(missing_domains))}"
            )
        definitions = [
            definition for definition in definitions if definition.domain in selected_domains
        ]
    available_domains = {definition.domain for definition in definitions}
    unknown_domains = (set(tools_by_domain or {}) | set(subagents_by_domain or {})) - (
        available_domains
    )
    if unknown_domains:
        raise LookupError(
            f"No agent configuration found for domain(s): {', '.join(sorted(unknown_domains))}"
        )

    subagents: list[CompiledSubAgent] = []
    for definition in definitions:
        domain_agent = create_domain_agent(
            definition.domain,
            config_dir=root,
            tools=(tools_by_domain or {}).get(definition.domain),
            additional_subagents=(subagents_by_domain or {}).get(definition.domain),
        )
        subagents.append(
            {
                "name": definition.domain,
                "description": definition.description,
                "runnable": _with_agent_files(
                    domain_agent,
                    _load_agent_files(definition, definition.domain, settings.agent_memory_dir),
                ),
            }
        )
    return subagents


def invoke_domain_agent(
    domain: str,
    message: str,
    *,
    config_dir: Path | None = None,
    tools: Sequence[BaseTool | Callable | dict[str, Any]] | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    definition = load_agent(config_dir or settings.agent_config_dir, domain)
    files = _load_agent_files(definition, domain, settings.agent_memory_dir)

    agent = create_domain_agent(domain, config_dir=config_dir, tools=tools)
    return agent.invoke({"messages": [{"role": "user", "content": message}], "files": files})
