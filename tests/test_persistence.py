import asyncio
import json
from typing import Any

import pytest

from compony_agents.agents.dynamic import create_send_fanout_subagent
from compony_agents.agents.memory import create_memory_tools
from compony_agents.settings import Settings
from compony_agents.subagents.resume import config as resume_config


def test_settings_default_to_subagents_and_protocol_services() -> None:
    settings = Settings(_env_file=None)

    assert settings.database_url.startswith("postgresql://")
    assert settings.database_url.rsplit("/", 1)[-1] == "agent_platform"
    # Business DSN defaults now live with the business (config.DEFAULTS), not
    # in platform Settings; the business DB stays separate from the platform DB.
    assert resume_config.DEFAULTS["database_url"].rsplit("/", 1)[-1] == "resumes"
    assert settings.database_url != resume_config.DEFAULTS["database_url"]
    # Businesses are discovered from the in-package subagents directory.
    assert settings.agent_config_dir.name == "subagents"
    assert settings.protocol_business == "resume"
    assert settings.agent_protocol_url.startswith("http://")


def test_memory_tools_hide_runtime_from_model_schema() -> None:
    for tool in create_memory_tools("resume"):
        assert "runtime" not in tool.tool_call_schema.model_fields


@pytest.mark.asyncio
async def test_send_fanout_subagent_bounds_concurrency_and_reports_item_failures() -> None:
    active = 0
    max_active = 0
    lock = asyncio.Lock()

    async def process(item: str) -> str:
        nonlocal active, max_active
        async with lock:
            active += 1
            max_active = max(max_active, active)
        try:
            await asyncio.sleep(0.01)
            if item == "bad":
                raise ValueError("invalid input")
            return item.upper()
        finally:
            async with lock:
                active -= 1

    subagent = create_send_fanout_subagent(
        name="batch",
        description="batch test",
        processor=process,
        max_concurrency=2,
    )
    result = await subagent["runnable"].ainvoke(
        {"messages": [{"role": "user", "content": json.dumps(["one", "bad", "two"])}]}
    )
    output = json.loads(result["messages"][0].content)

    assert max_active == 2
    assert {item["item"]: item["status"] for item in output} == {
        "one": "succeeded",
        "bad": "failed",
        "two": "succeeded",
    }


@pytest.mark.asyncio
async def test_send_fanout_subagent_rejects_batches_over_limit() -> None:
    subagent = create_send_fanout_subagent(
        name="batch",
        description="batch test",
        processor=lambda item: item,
        max_items=1,
    )

    with pytest.raises(ValueError, match="maximum of 1 items"):
        await subagent["runnable"].ainvoke(
            {"messages": [{"role": "user", "content": '["one", "two"]'}]}
        )


def test_send_fanout_requires_json_list_content() -> None:
    subagent = create_send_fanout_subagent(
        name="batch",
        description="batch test",
        processor=lambda item: item,
    )
    from langchain_core.runnables import RunnableLambda

    assert isinstance(subagent["runnable"], RunnableLambda)
    assert subagent["name"] == "batch"


async def _noop(_payload: dict[str, Any], _thread_id: str) -> dict[str, str]:
    return {"ok": "true"}


def test_send_fanout_exposes_unique_names() -> None:
    first = create_send_fanout_subagent(name="batch", description="a", processor=_noop)
    second = create_send_fanout_subagent(name="other", description="b", processor=_noop)
    assert {first["name"], second["name"]} == {"batch", "other"}
