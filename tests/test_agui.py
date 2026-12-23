from fastapi.testclient import TestClient

from compony_agents.api import app
from compony_agents.settings import get_settings


def test_agui_capabilities_advertise_openbot_guidance() -> None:
    response = TestClient(app).get("/agent/capabilities")

    assert response.status_code == 200
    assert response.json()["custom"]["openbot.runGuidance"] == {"version": 1}


def test_agui_capabilities_require_configured_bearer_token(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "agui_api_key", "test-token")
    client = TestClient(app)

    assert client.get("/agent/capabilities").status_code == 401
    response = client.get(
        "/agent/capabilities",
        headers={"Authorization": "Bearer test-token"},
    )
    assert response.status_code == 200


def test_agui_endpoint_allows_configured_browser_origin() -> None:
    response = TestClient(app).options(
        "/agent",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
