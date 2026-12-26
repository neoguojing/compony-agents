import pytest
from pydantic import ValidationError

from compony_agents.settings import Settings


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
    assert settings.protocol_server_port == 2024
    assert settings.enabled_subagents == "*"
