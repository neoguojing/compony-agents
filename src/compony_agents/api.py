from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from compony_agents.agents.registry import discover_agents
from compony_agents.agui import register_agui_endpoint
from compony_agents.settings import get_settings

app = FastAPI(title="Compony Agents", version="0.1.0")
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
    agents = discover_agents(get_settings().agent_config_dir)
    return {
        "agents": [
            {
                "domain": agent.domain,
                "subagents": list(agent.subagents),
                "skills": list(agent.skills),
            }
            for agent in agents
        ]
    }
