from pathlib import Path

import pytest
from pydantic import ValidationError

from compony_agents.settings import Settings


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("protocol_server_port", 0),
        ("agent_recursion_limit", 0),
        ("resume_mcp_port", 0),
        ("resume_protocol_server_port", 0),
    ],
)
def test_runtime_settings_reject_invalid_values(setting: str, value: int) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{setting: value})


def test_settings_have_explicit_defaults() -> None:
    settings = Settings(_env_file=None)

    assert settings.openai_model == "qwen-27b"
    assert settings.openai_base_url == "http://localhost:4000/v1"
    assert settings.litellm_master_key
    assert settings.model_disable_thinking is True
    assert settings.agui_api_key == ""
    assert settings.agui_allowed_origins == "http://localhost:4173"
    assert settings.enabled_subagents == "*"
    assert settings.agent_recursion_limit == 60
    assert settings.database_url.rsplit("/", 1)[-1] == "agent_platform"
    assert settings.protocol_server_host == "127.0.0.1"
    assert settings.protocol_server_port == 2024
    assert settings.protocol_api_key == ""
    assert settings.agent_protocol_url == "http://localhost:2024"
    assert settings.agent_webhook_url == "http://localhost:8000/api/webhooks/agent-run"

    resume = settings.resume
    assert resume.file_dir == Path("data/resumes")
    assert resume.mcp_url == "http://localhost:4000/resume_mcp/mcp"
    assert resume.database_url == "postgresql://admin:123456@localhost:5432/resumes"
    assert resume.mcp_host == "127.0.0.1"
    assert resume.mcp_port == 8002
    assert resume.protocol_server_host == "127.0.0.1"
    assert resume.protocol_server_port == 2024
    assert resume.protocol_url == "http://localhost:2024"
    assert resume.webhook_url == "http://localhost:8000/api/webhooks/agent-run"


def test_resume_settings_read_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RESUME_FILE_DIR", "/var/lib/resumes")
    monkeypatch.setenv("RESUME_MCP_URL", "http://mcp.test/mcp")
    monkeypatch.setenv("RESUME_DATABASE_URL", "postgresql://u:p@db:5432/resumes")
    monkeypatch.setenv("RESUME_MCP_HOST", "0.0.0.0")
    monkeypatch.setenv("RESUME_MCP_PORT", "8100")
    monkeypatch.setenv("RESUME_PROTOCOL_SERVER_HOST", "0.0.0.0")
    monkeypatch.setenv("RESUME_PROTOCOL_SERVER_PORT", "2030")
    monkeypatch.setenv("RESUME_PROTOCOL_URL", "http://resume-proto:2030")
    monkeypatch.setenv("RESUME_WEBHOOK_URL", "http://api:8000/hook")

    resume = Settings(_env_file=None).resume

    assert resume.file_dir == Path("/var/lib/resumes")
    assert resume.mcp_url == "http://mcp.test/mcp"
    assert resume.database_url == "postgresql://u:p@db:5432/resumes"
    assert resume.mcp_host == "0.0.0.0"
    assert resume.mcp_port == 8100
    assert resume.protocol_server_host == "0.0.0.0"
    assert resume.protocol_server_port == 2030
    assert resume.protocol_url == "http://resume-proto:2030"
    assert resume.webhook_url == "http://api:8000/hook"


def test_blank_resume_file_dir_falls_back_to_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RESUME_FILE_DIR", "   ")

    assert Settings(_env_file=None).resume.file_dir == Path("data/resumes")


def test_settings_load_dotenv_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "AGUI_API_KEY",
        "ENABLED_SUBAGENTS",
        "RESUME_FILE_DIR",
        "RESUME_MCP_PORT",
    ):
        monkeypatch.delenv(key, raising=False)
    env_file = tmp_path / "test.env"
    env_file.write_text(
        "AGUI_API_KEY=dotenv-key\n"
        "ENABLED_SUBAGENTS=resume\n"
        "RESUME_FILE_DIR=/srv/resumes\n"
        "RESUME_MCP_PORT=9002\n",
        encoding="utf-8",
    )

    settings = Settings(_env_file=env_file)

    assert settings.agui_api_key == "dotenv-key"
    assert settings.enabled_subagents == "resume"
    assert settings.resume.file_dir == Path("/srv/resumes")
    assert settings.resume.mcp_port == 9002


def test_business_protocol_url_resolution_order(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RESUME_PROTOCOL_URL", raising=False)
    monkeypatch.delenv("TALENT_PROTOCOL_URL", raising=False)
    settings = Settings(_env_file=None, agent_protocol_url="http://global:2024")

    assert settings.business_protocol_url("resume") == "http://global:2024"
    assert settings.business_protocol_url("talent") == "http://global:2024"

    monkeypatch.setenv("RESUME_PROTOCOL_URL", "http://resume-agent:2025")
    overridden = Settings(_env_file=None, agent_protocol_url="http://global:2024")
    assert overridden.business_protocol_url("resume") == "http://resume-agent:2025"
    assert overridden.business_protocol_url("talent") == "http://global:2024"


def test_business_webhook_url_resolution_order(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RESUME_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("TALENT_WEBHOOK_URL", raising=False)
    settings = Settings(
        _env_file=None,
        agent_webhook_url="http://api:8000/api/webhooks/agent-run",
    )

    assert settings.business_webhook_url("resume") == "http://api:8000/api/webhooks/agent-run"

    monkeypatch.setenv("RESUME_WEBHOOK_URL", "http://resume-hook/cb")
    overridden = Settings(
        _env_file=None,
        agent_webhook_url="http://api:8000/api/webhooks/agent-run",
    )
    assert overridden.business_webhook_url("resume") == "http://resume-hook/cb"
    assert overridden.business_webhook_url("talent") == "http://api:8000/api/webhooks/agent-run"
