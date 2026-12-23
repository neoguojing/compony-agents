from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from deepagents import SubAgent, create_deep_agent
from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.tools import BaseTool
from langchain_openai import ChatOpenAI
from langgraph.types import Checkpointer

from compony_agents.agents.registry import load_agent
from compony_agents.settings import get_settings


def create_domain_agent(
    domain: str,
    *,
    config_dir: Path | None = None,
    tools: Sequence[BaseTool | Callable | dict[str, Any]] | None = None,
    middleware: Sequence[AgentMiddleware] | None = None,
    checkpointer: Checkpointer | None = None,
):
    settings = get_settings()
    definition = load_agent(config_dir or settings.agent_config_dir, domain)
    model = ChatOpenAI(
        model=settings.openai_model,
        api_key=settings.litellm_master_key,
        base_url=settings.openai_base_url,
    )
    subagents: list[SubAgent] = []
    for instruction_file in sorted(definition.directory.glob("subagents/*/agent.md")):
        name = instruction_file.parent.name
        subagents.append(
            {
                "name": name,
                "description": f"Delegate relevant tasks to the {name} specialist.",
                "system_prompt": instruction_file.read_text(encoding="utf-8"),
            }
        )

    skills = [f"/skills/{name}/" for name in definition.skills]
    memory_file = settings.agent_memory_dir / domain / "AGENTS.md"
    memory = ["/memory/AGENTS.md"] if memory_file.is_file() else None
    return create_deep_agent(
        model=model,
        tools=tools,
        system_prompt=definition.instructions,
        subagents=subagents,
        skills=skills,
        memory=memory,
        middleware=middleware,
        checkpointer=checkpointer,
    )


def invoke_domain_agent(
    domain: str,
    message: str,
    *,
    config_dir: Path | None = None,
    tools: Sequence[BaseTool | Callable | dict[str, Any]] | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    definition = load_agent(config_dir or settings.agent_config_dir, domain)
    files = {
        f"/skills/{skill}/SKILL.md": {
            "content": (definition.directory / "skills" / skill / "SKILL.md").read_text(
                encoding="utf-8"
            ),
            "encoding": "utf-8",
        }
        for skill in definition.skills
    }
    memory_file = settings.agent_memory_dir / domain / "AGENTS.md"
    if memory_file.is_file():
        files["/memory/AGENTS.md"] = {
            "content": memory_file.read_text(encoding="utf-8"),
            "encoding": "utf-8",
        }

    agent = create_domain_agent(domain, config_dir=config_dir, tools=tools)
    return agent.invoke({"messages": [{"role": "user", "content": message}], "files": files})
