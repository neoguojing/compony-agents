from types import SimpleNamespace

import pytest

from compony_agents.subagents import registry
from compony_agents.subagents.registry import BUSINESSES, enabled_businesses
from compony_agents.subagents.resume import business

REQUIRED_SURFACE = [
    "NAME",
    "DESCRIPTION",
    "WORKFLOW_SUBAGENTS",
    "ASYNC_ASSISTANTS",
    "MCP_SERVER",
    "MCP_TOOLS",
    "mcp_connection",
    "tools",
    "workflow_subagents",
    "task_handlers",
    "async_subagents",
    "build_mcp_server",
]


def test_every_registered_business_exposes_the_full_surface() -> None:
    for name, module in BUSINESSES.items():
        for attribute in REQUIRED_SURFACE:
            assert hasattr(module, attribute), f"{name} missing {attribute}"


def test_enabled_businesses_defaults_to_all_and_filters_explicitly() -> None:
    settings = SimpleNamespace(enabled_subagents="*")
    assert enabled_businesses(settings) == list(BUSINESSES.values())

    selected = enabled_businesses(SimpleNamespace(enabled_subagents="resume"))
    assert [business.NAME for business in selected] == ["resume"]


def test_enabled_businesses_rejects_unknown_ids() -> None:
    with pytest.raises(LookupError, match="Unknown business"):
        enabled_businesses(SimpleNamespace(enabled_subagents="ghost"))


def test_resume_workflow_and_async_declarations_are_consistent() -> None:
    workflow_ids = set(business.WORKFLOW_SUBAGENTS)
    assistant_ids = {spec["graph_id"] for spec in business.ASYNC_ASSISTANTS}

    # Async assistants must be the same graphs the sync domain agent hosts.
    assert assistant_ids == workflow_ids
    # Subagent names declared by the factory exist for the supervisor UI wiring.
    assert set(business.WORKFLOW_SUBAGENTS.values()) == {
        "resume_parser",
        "resume_batch_parser",
    }
    assert business.MCP_SERVER == "resume"


def test_resume_async_specs_point_at_protocol_server(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = SimpleNamespace(agent_protocol_url="http://agent-server:2024", protocol_api_key="")
    specs = business.async_subagents(settings)

    assert {spec["url"] for spec in specs} == {"http://agent-server:2024"}
    assert {spec["graph_id"] for spec in specs} == set(business.WORKFLOW_SUBAGENTS)

    secure = SimpleNamespace(agent_protocol_url="http://agent-server:2024", protocol_api_key="k")
    assert business.async_subagents(secure)[0]["headers"] == {"Authorization": "Bearer k"}

    # No URL configured -> ASGI/co-deploy semantics (omit url) instead of broken HTTP.
    bare = business.async_subagents(SimpleNamespace(agent_protocol_url="", protocol_api_key=""))
    assert all("url" not in spec for spec in bare)


def test_resume_mcp_declaration_is_code_side() -> None:
    assert business.MCP_SERVER == "resume"
    config = business.mcp_connection(
        SimpleNamespace(resume_mcp_url="http://x/mcp", litellm_master_key="k")
    )
    assert config["transport"] == "streamable_http"
    assert config["url"] == "http://x/mcp"


def test_registry_module_is_the_single_integration_point() -> None:
    # The supervisor only knows businesses through this registry.
    assert registry.BUSINESSES["resume"] is business
