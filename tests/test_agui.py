from pathlib import Path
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
    subagents_dir = Path(api.__file__).parent / "subagents"
    monkeypatch.setattr(
        api,
        "get_settings",
        lambda: SimpleNamespace(agent_config_dir=subagents_dir, enabled_subagents="*"),
    )

    payload = api.list_agents()
    [resume] = payload["agents"]

    assert resume["domain"] == "resume"
    assert resume["subagents"] == ["resume_parser", "resume_batch_parser"]
    assert "recruiter-memory" in resume["skills"]
    assert payload["async_subagents"]["resume"] == [
        "resume-async-pdf-parse",
        "resume-async-batch-parse",
    ]
    assert payload["registered_businesses"] == ["resume"]
