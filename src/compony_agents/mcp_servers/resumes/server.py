"""Private MCP service exposing CRUD operations for recruiter resume records."""

import os
from functools import lru_cache
from typing import Any

from mcp.server.fastmcp import FastMCP

from compony_agents.domains.resume.models import ResumeCreate, ResumeUpdate
from compony_agents.mcp_servers.resumes.store import PostgresResumeStore
from compony_agents.settings import get_settings

mcp = FastMCP(
    "Resume records",
    host=os.getenv("RESUME_MCP_HOST", "127.0.0.1"),
    port=int(os.getenv("RESUME_MCP_PORT", "8002")),
    stateless_http=True,
)


@lru_cache(maxsize=4)
def _store_for_dsn(dsn: str) -> PostgresResumeStore:
    return PostgresResumeStore(dsn)


def _store() -> PostgresResumeStore:
    return _store_for_dsn(get_settings().resume_database_url)


@mcp.tool()
def create_resume(resume: ResumeCreate) -> dict[str, Any]:
    """Create a candidate resume record from validated parser output."""
    return _store().create(resume).model_dump(mode="json")


@mcp.tool()
def get_resume(resume_id: str) -> dict[str, Any] | None:
    """Get one resume record by its ID."""
    record = _store().get(resume_id)
    return record.model_dump(mode="json") if record else None


@mcp.tool()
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


@mcp.tool()
def update_resume(resume_id: str, updates: ResumeUpdate) -> dict[str, Any]:
    """Update fields supplied for an existing resume record."""
    return _store().update(resume_id, updates).model_dump(mode="json")


@mcp.tool()
def delete_resume(resume_id: str) -> dict[str, str]:
    """Permanently delete a resume record."""
    _store().delete(resume_id)
    return {"id": resume_id, "status": "deleted"}


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
