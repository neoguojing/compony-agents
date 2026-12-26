"""Explicit business registry: the only place businesses are wired into the platform.

A business module must expose: NAME, DESCRIPTION, WORKFLOW_SUBAGENTS,
ASYNC_ASSISTANTS, tools(), workflow_subagents(), task_handlers(),
async_subagents(), build_mcp_server(). Code is the registry — nothing is
imported dynamically from configuration.
"""

from types import ModuleType
from typing import Any

from compony_agents.subagents.resume import business as resume_business

BUSINESSES: dict[str, ModuleType] = {
    resume_business.NAME: resume_business,
}


def enabled_businesses(settings: Any) -> list[ModuleType]:
    """Select businesses via ENABLED_SUBAGENTS ('*' = all registered)."""
    requested = {
        name.strip()
        for name in getattr(settings, "enabled_subagents", "*").split(",")
        if name.strip()
    }
    if not requested or "*" in requested:
        return list(BUSINESSES.values())
    unknown = requested - BUSINESSES.keys()
    if unknown:
        known = ", ".join(sorted(BUSINESSES)) or "(none)"
        raise LookupError(
            f"Unknown business id(s): {', '.join(sorted(unknown))}. Registered: {known}"
        )
    return [BUSINESSES[name] for name in sorted(requested)]
