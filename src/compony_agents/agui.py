from hmac import compare_digest

from ag_ui_langgraph import add_langgraph_fastapi_endpoint
from fastapi import FastAPI, HTTPException, Request

from compony_agents.agents.main_agent import create_openbot_agent
from compony_agents.settings import get_settings


def authorize_openbot_guidance(request: Request) -> bool:
    """Only trust OpenBot run-guidance context when its bearer key is configured."""
    expected_key = get_settings().agui_api_key
    if not expected_key:
        return False

    authorization = request.headers.get("authorization", "")
    if not compare_digest(authorization, f"Bearer {expected_key}"):
        raise HTTPException(status_code=401, detail="Invalid AG-UI bearer token")
    return True


def register_agui_endpoint(app: FastAPI) -> None:
    agent = create_openbot_agent()
    add_langgraph_fastapi_endpoint(
        app,
        agent,
        "/agent",
        authorize_guidance=authorize_openbot_guidance,
    )
