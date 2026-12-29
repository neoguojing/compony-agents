from hmac import compare_digest
from typing import Any

from ag_ui_langgraph import LangGraphAgent, add_langgraph_fastapi_endpoint
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from compony_agents.main_agent import create_agui_agent
from compony_agents.settings import get_settings

_agui_agent: LangGraphAgent | None = None


def get_agui_agent() -> LangGraphAgent:
    """Return the shared AG-UI/main graph agent instance."""
    global _agui_agent
    if _agui_agent is None:
        _agui_agent = create_agui_agent()
    return _agui_agent


def get_main_graph() -> Any:
    """Return the compiled main graph shared with the AG-UI endpoint."""
    return get_agui_agent().graph


def register_agui_endpoint(app: FastAPI) -> None:
    @app.middleware("http")
    async def authorize_agui_requests(request: Request, call_next):
        expected_key = get_settings().agui_api_key
        if (
            expected_key
            and request.method != "OPTIONS"
            and request.url.path == "/agent"
            and not compare_digest(
                request.headers.get("authorization", ""),
                f"Bearer {expected_key}",
            )
        ):
            return JSONResponse(status_code=401, content={"detail": "Invalid AG-UI bearer token"})
        return await call_next(request)

    add_langgraph_fastapi_endpoint(app, get_agui_agent(), "/agent")
