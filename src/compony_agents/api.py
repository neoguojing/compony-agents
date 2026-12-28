from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from compony_agents.agui import register_agui_endpoint
from compony_agents.persistence import get_postgres_resources
from compony_agents.settings import get_settings
from compony_agents.subagents.registry import get_registry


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
    registry = get_registry()
    businesses = registry.enabled_businesses(settings)
    sync_businesses = registry.synchronous_businesses(businesses)
    agents: list[dict[str, object]] = []
    for business in sync_businesses:
        configs = business.subagent_configs()
        agents.append(
            {
                "business": business.name,
                "subagents": [subagent["name"] for subagent in configs],
                "skills": sorted(
                    {skill for subagent in configs for skill in (subagent.get("skills") or [])}
                ),
            }
        )
    async_by_business: dict[str, list[str]] = {
        business.name: [spec["name"] for spec in business.async_subagent_configs()]
        for business in businesses
    }
    return {
        "agents": agents,
        "async_subagents": async_by_business,
        "registered_businesses": registry.names,
    }
