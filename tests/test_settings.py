import pytest
from pydantic import ValidationError

from compony_agents.settings import Settings


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("async_task_poll_seconds", 0),
        ("async_task_lease_seconds", 0),
        ("async_task_max_attempts", 0),
    ],
)
def test_worker_settings_reject_non_positive_values(setting: str, value: int) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{setting: value})
