from pathlib import Path

import pytest
from pydantic import ValidationError

from compony_agents.settings import BusinessConfig, Settings


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("protocol_server_port", 0),
        ("subagent_tool_thread_limit", -1),
        ("subagent_tool_run_limit", -1),
        ("start_async_task_run_limit", -1),
        ("task_delegate_run_limit", -1),
    ],
)
def test_runtime_settings_reject_invalid_values(setting: str, value: int) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{setting: value})


def test_protocol_service_defaults() -> None:
    settings = Settings(_env_file=None)

    assert settings.protocol_business == "resume"
    assert settings.protocol_businesses == ""
    assert settings.protocol_shared_url == ""
    assert settings.protocol_server_port == 2024
    assert settings.enabled_subagents == "*"


def test_business_config_resolves_env_namespace(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TALENT_MCP_URL", "http://talent-mcp:8002/mcp")
    monkeypatch.setenv("TALENT_FILE_DIR", "/var/lib/talent")
    config = BusinessConfig("talent")

    assert config.get("mcp_url", "http://fallback") == "http://talent-mcp:8002/mcp"
    assert config.get_path("file_dir") == Path("/var/lib/talent")
    # Unknown keys fall back to the caller-provided default.
    assert config.get("database_url", "sqlite://") == "sqlite://"
    # Another business never sees this namespace.
    assert BusinessConfig("other").get("mcp_url") == ""


def test_business_config_ignores_unset_dotenv_entries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_file = tmp_path / "contract.env"
    env_file.write_text("TALENT_MCP_URL=\nTALENT_ENABLED=\n", encoding="utf-8")
    monkeypatch.delenv("TALENT_MCP_URL", raising=False)
    monkeypatch.delenv("TALENT_ENABLED", raising=False)

    config = BusinessConfig("talent", (str(env_file),))

    assert config.lookup("mcp_url") == ""
    assert config.get("mcp_url", "fallback") == ""
    assert config.get_bool("enabled", True) is False


def test_business_protocol_url_resolution_order(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RESUME_PROTOCOL_URL", raising=False)
    monkeypatch.delenv("TALENT_PROTOCOL_URL", raising=False)
    monkeypatch.delenv("PROTOCOL_SHARED_URL", raising=False)
    settings = Settings(
        _env_file=None,
        agent_protocol_url="http://global:2024",
        protocol_shared_url="",
    )

    # No per-business config -> global AGENT_PROTOCOL_URL (backward compatible).
    assert settings.business_protocol_url("resume") == "http://global:2024"

    # PROTOCOL_SHARED_URL (one multi-tenant server) wins over the global default.
    shared = Settings(_env_file=None, agent_protocol_url="http://global:2024")
    shared.protocol_shared_url = "http://shared:2024"
    assert shared.business_protocol_url("resume") == "http://shared:2024"

    # Per-business <BIZ>_PROTOCOL_URL wins over everything (isolated instances).
    monkeypatch.setenv("TALENT_PROTOCOL_URL", "http://talent-agent:2025")
    assert shared.business_protocol_url("talent") == "http://talent-agent:2025"
    assert shared.business_protocol_url("resume") == "http://shared:2024"
