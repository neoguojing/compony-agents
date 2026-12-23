from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AgentDefinition:
    domain: str
    directory: Path
    instructions: str
    description: str
    subagents: tuple[str, ...]
    skills: tuple[str, ...]


def _description_from_instructions(instructions: str, domain: str) -> str:
    for line in instructions.splitlines():
        description = line.strip()
        if description and not description.startswith("#"):
            return description
    return f"Specialist for {domain.replace('_', ' ')} tasks."


def discover_agents(root: Path) -> list[AgentDefinition]:
    """Discover domain agents from directories containing an agent.md file."""
    if not root.exists():
        return []
    if not root.is_dir():
        raise NotADirectoryError(f"Agent configuration path is not a directory: {root}")

    agents = []
    for instruction_file in sorted(root.glob("*/agent.md")):
        directory = instruction_file.parent
        instructions = instruction_file.read_text(encoding="utf-8")
        subagents = tuple(
            sorted(path.parent.name for path in directory.glob("subagents/*/agent.md"))
        )
        skills = tuple(sorted(path.parent.name for path in directory.glob("skills/*/SKILL.md")))
        agents.append(
            AgentDefinition(
                domain=directory.name,
                directory=directory,
                instructions=instructions,
                description=_description_from_instructions(instructions, directory.name),
                subagents=subagents,
                skills=skills,
            )
        )
    return agents


def load_agent(root: Path, domain: str) -> AgentDefinition:
    for agent in discover_agents(root):
        if agent.domain == domain:
            return agent
    raise LookupError(f"No agent configuration found for domain: {domain}")
