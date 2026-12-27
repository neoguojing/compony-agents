from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from compony_agents.agents.registry import discover_agents
from compony_agents.agui import register_agui_endpoint
from compony_agents.persistence import get_postgres_resources
from compony_agents.settings import get_settings
from compony_agents.subagents.registry import (
    BUSINESSES,
    enabled_businesses,
    synchronous_businesses,
)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    database_url = get_settings().database_url
    if not database_url:
        yield
        return
    resources = get_postgres_resources(database_url)
    try:
        resources.setup()
        await resources.setup_async()
    except Exception as error:
        raise RuntimeError(
            "DATABASE_URL is configured but PostgreSQL is not reachable. "
            "Start the database (see develop.md) or set DATABASE_URL to an empty "
            "value to run with in-process checkpoint/store."
        ) from error
    try:
        yield
    finally:
        await resources.aclose()


app = FastAPI(title="Compony Agents", version="0.1.0", lifespan=lifespan)
settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip() for origin in settings.agui_allowed_origins.split(",") if origin.strip()
    ],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)
register_agui_endpoint(app)


@app.get("/healthz", tags=["operations"])
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/agents", tags=["agents"])
def list_agents() -> dict[str, object]:
    settings = get_settings()
    businesses = enabled_businesses(settings)
    sync_businesses = synchronous_businesses(businesses)
    enabled_domains = {business.NAME for business in sync_businesses}
    agents = [
        agent
        for agent in discover_agents(settings.agent_config_dir)
        if agent.domain in enabled_domains
    ]
    subagents_by_domain = {agent.domain: list(agent.subagents) for agent in agents}
    async_by_domain: dict[str, list[str]] = {}
    for business in sync_businesses:
        subagents = subagents_by_domain.setdefault(business.NAME, [])
        for subagent_name in business.WORKFLOW_SUBAGENTS.values():
            if subagent_name not in subagents:
                subagents.append(subagent_name)
    for business in businesses:
        async_by_domain[business.NAME] = [spec["name"] for spec in business.ASYNC_ASSISTANTS]
    return {
        "agents": [
            {
                "domain": agent.domain,
                "subagents": subagents_by_domain[agent.domain],
                "skills": list(agent.skills),
            }
            for agent in agents
        ],
        "async_subagents": async_by_domain,
        "registered_businesses": sorted(BUSINESSES),
    }
