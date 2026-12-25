from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from compony_agents.agents.registry import discover_agents
from compony_agents.agui import register_agui_endpoint
from compony_agents.platform.persistence import get_postgres_resources
from compony_agents.platform.registry import WORKFLOW_SUBAGENTS, discover_modules
from compony_agents.settings import get_settings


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
def list_agents() -> dict[str, list[dict[str, str | list[str]]]]:
    settings = get_settings()
    modules = discover_modules(settings.module_config_dir, settings.enabled_modules)
    enabled_domains = {module.agent_domain for module in modules if module.agent_domain}
    agents = [
        agent
        for agent in discover_agents(settings.agent_config_dir)
        if agent.domain in enabled_domains
    ]
    subagents_by_domain = {agent.domain: list(agent.subagents) for agent in agents}
    for module in modules:
        if module.agent_domain is None:
            continue
        subagents = subagents_by_domain.get(module.agent_domain)
        if subagents is None:
            continue
        for workflow_id in module.workflows:
            subagent_name = WORKFLOW_SUBAGENTS[workflow_id]
            if subagent_name not in subagents:
                subagents.append(subagent_name)
    return {
        "agents": [
            {
                "domain": agent.domain,
                "subagents": subagents_by_domain[agent.domain],
                "skills": list(agent.skills),
            }
            for agent in agents
        ]
    }


@app.get("/modules", tags=["modules"])
def list_modules() -> dict[str, list[dict[str, object]]]:
    settings = get_settings()
    modules = discover_modules(settings.module_config_dir, settings.enabled_modules)
    return {
        "modules": [
            {
                "id": module.id,
                "version": module.version,
                "description": module.description,
                "agent_domain": module.agent_domain,
                "mcp_tools": module.mcp_tools,
                "workflows": list(module.workflows),
                "background_workflows": list(module.background_workflows),
            }
            for module in modules
        ]
    }
