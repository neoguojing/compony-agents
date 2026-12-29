from compony_agents.settings import Settings


def test_settings_default_to_subagents_and_protocol_services() -> None:
    settings = Settings(_env_file=None)

    assert settings.database_url.startswith("postgresql://")
    assert settings.database_url.rsplit("/", 1)[-1] == "agent_platform"
    # The resume business uses its own logical database, separate from agent_platform.
    assert settings.resume.database_url.rsplit("/", 1)[-1] == "resumes"
    assert settings.database_url != settings.resume.database_url
    assert settings.agent_protocol_url.startswith("http://")
