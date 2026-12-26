"""Private MCP service exposing CRUD operations for recruiter resume records."""

import os
from collections.abc import Callable
from functools import lru_cache
from typing import Any

from mcp.server.fastmcp import FastMCP

from compony_agents.settings import get_settings
from compony_agents.subagents.resume import config
from compony_agents.subagents.resume.mcp.store import PostgresResumeStore
from compony_agents.subagents.resume.models import ResumeCreate, ResumeUpdate


def _server_kwargs() -> dict[str, Any]:
    return {
        "host": os.getenv("RESUME_MCP_HOST", "0.0.0.0"),
        "port": int(os.getenv("RESUME_MCP_PORT", "8002")),
        "stateless_http": True,
    }


@lru_cache(maxsize=4)
def _store_for_dsn(dsn: str) -> PostgresResumeStore:
    return PostgresResumeStore(dsn)


def _store() -> PostgresResumeStore:
    return _store_for_dsn(config.database_url(get_settings()))


def create_resume(resume: ResumeCreate) -> dict[str, Any]:
    """Create a candidate resume record from validated parser output."""
    return _store().create(resume).model_dump(mode="json")


def get_resume(resume_id: str) -> dict[str, Any] | None:
    """Get one resume record by its ID."""
    record = _store().get(resume_id)
    return record.model_dump(mode="json") if record else None


def search_resumes(
    query: str = "",
    skills: list[str] | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Search resumes by candidate text and required skills."""
    return [
        record.model_dump(mode="json")
        for record in _store().search(query=query, skills=skills, limit=limit)
    ]


def update_resume(resume_id: str, updates: ResumeUpdate) -> dict[str, Any]:
    """Update fields supplied for an existing resume record."""
    return _store().update(resume_id, updates).model_dump(mode="json")


def delete_resume(resume_id: str) -> dict[str, str]:
    """Permanently delete a resume record."""
    _store().delete(resume_id)
    return {"id": resume_id, "status": "deleted"}


TOOL_FUNCTIONS: tuple[Callable[..., Any], ...] = (
    create_resume,
    get_resume,
    search_resumes,
    update_resume,
    delete_resume,
)


def build_server() -> FastMCP:
    """Return a fresh resume FastMCP; run standalone via `python -m` in its own service."""
    server = FastMCP("Resume records", **_server_kwargs())
    for tool in TOOL_FUNCTIONS:
        server.tool()(tool)
    return server


# Module-level instance kept for tests and standalone `python -m` execution.
mcp = build_server()


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
