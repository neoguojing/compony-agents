from compony_agents.settings import Settings
from compony_agents.subagents.resume.mcp.server import DEFAULT_DATABASE_URL


def test_settings_default_to_subagents_and_protocol_services() -> None:
    settings = Settings(_env_file=None)

    assert settings.database_url.startswith("postgresql://")
    assert settings.database_url.rsplit("/", 1)[-1] == "agent_platform"
    # The resume MCP service DSN default lives with the MCP server module,
    # separate from the platform DB.
    assert DEFAULT_DATABASE_URL.rsplit("/", 1)[-1] == "resumes"
    assert settings.database_url != DEFAULT_DATABASE_URL
    assert settings.protocol_graph_id == ""
    assert settings.agent_protocol_url.startswith("http://")
