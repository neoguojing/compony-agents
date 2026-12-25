<<<<<<< HEAD
from pathlib import Path
from types import SimpleNamespace

=======
>>>>>>> 056a68643c0e639af2b25e44de24167af15b529f
import pytest
from fastapi.testclient import TestClient

from compony_agents import api
from compony_agents.settings import get_settings

app = api.app


@pytest.fixture(autouse=True)
def disable_postgres_for_api_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "database_url", "")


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


def test_agents_endpoint_reports_enabled_domain_and_workflow_subagents(
    monkeypatch,
) -> None:
    config_dir = Path(api.__file__).parent / "config"
    monkeypatch.setattr(
        api,
        "get_settings",
        lambda: SimpleNamespace(
            module_config_dir=config_dir / "modules",
            agent_config_dir=config_dir / "domains",
            enabled_modules="*",
        ),
    )

    [resume] = api.list_agents()["agents"]

    assert resume["domain"] == "resume"
    assert resume["subagents"] == ["resume_parser", "resume_batch_parser"]
    assert "recruiter-memory" in resume["skills"]
