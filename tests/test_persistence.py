from compony_agents.agents.memory import create_memory_tools
from compony_agents.settings import Settings
from compony_agents.subagents.resume.business import ResumeBusiness


def test_settings_default_to_subagents_and_protocol_services() -> None:
    settings = Settings(_env_file=None)

    assert settings.database_url.startswith("postgresql://")
    assert settings.database_url.rsplit("/", 1)[-1] == "agent_platform"
    # Business DSN defaults now live with the business class, not in platform
    # Settings; the business DB stays separate from the platform DB.
    assert ResumeBusiness.DEFAULTS["database_url"].rsplit("/", 1)[-1] == "resumes"
    assert settings.database_url != ResumeBusiness.DEFAULTS["database_url"]
    # Businesses are discovered from the in-package subagents directory.
    assert settings.agent_config_dir.name == "subagents"
    assert settings.protocol_business == "resume"
    assert settings.agent_protocol_url.startswith("http://")


def test_memory_tools_hide_runtime_from_model_schema() -> None:
    for tool in create_memory_tools("resume"):
        assert "runtime" not in tool.tool_call_schema.model_fields
