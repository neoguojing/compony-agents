from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from compony_agents import api
from compony_agents.settings import get_settings

app = api.app


@pytest.fixture(autouse=True)
def _in_process_persistence(monkeypatch: pytest.MonkeyPatch) -> None:
    # 空 DATABASE_URL 走进程内 checkpoint/store，令端点装配测试不依赖 PostgreSQL。
    monkeypatch.setattr(get_settings(), "database_url", "")


def test_agui_endpoint_is_registered() -> None:
    response = TestClient(app).post("/agent", json={})

    assert response.status_code == 422


def test_agui_endpoint_requires_configured_bearer_token(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "agui_api_key", "test-token")
    client = TestClient(app)

    assert client.post("/agent", json={}).status_code == 401
    response = client.post(
        "/agent",
        json={},
        headers={"Authorization": "Bearer test-token"},
    )
    assert response.status_code == 422


def test_agui_cors_follows_configured_origins() -> None:
    # 断言与当前生效配置自洽，不再把 .env 的具体取值写死进测试。
    configured = get_settings().agui_allowed_origins
    client = TestClient(app)
    origin = configured.split(",")[0].strip() if configured and configured != "*" else "http://any"
    response = client.options(
        "/agent",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )

    assert response.status_code == 200
    allow_origin = response.headers["access-control-allow-origin"]
    if configured == "*":
        assert allow_origin == "*"
    else:
        assert allow_origin == origin


def test_agents_endpoint_reports_enabled_business_and_subagents(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        api,
        "get_settings",
        lambda: SimpleNamespace(enabled_subagents="*"),
    )

    payload = api.list_agents()
    assert payload["agents"] == []
    assert payload["async_subagents"]["resume"] == [
        "resume-async-pdf-parse",
    ]
    assert payload["registered_businesses"] == ["resume"]


def test_agents_endpoint_lists_declarative_agent_subagents(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from compony_agents.subagents.business import Business

    class TalentBusiness(Business):
        name = "talent"
        description = "Talent."
        subagents = (
            {
                "name": "advisor",
                "description": "Answers policy questions.",
                "system_prompt": "Answer policy questions.",
                "skills": ["/skills/advisor/"],
            },
            {
                "name": "screen",
                "description": "Screens one candidate.",
                "system_prompt": "Screen one candidate.",
            },
        )

    business = TalentBusiness()
    from compony_agents.subagents.registry import BusinessRegistry

    factory = BusinessRegistry.from_businesses({"talent": business})
    monkeypatch.setattr(
        api,
        "get_settings",
        lambda: SimpleNamespace(enabled_subagents="*"),
    )
    monkeypatch.setattr(api, "get_registry", lambda: factory)

    payload = api.list_agents()

    assert payload["agents"] == [
        {
            "business": "talent",
            "subagents": ["advisor", "screen"],
            "skills": ["/skills/advisor/"],
        }
    ]
