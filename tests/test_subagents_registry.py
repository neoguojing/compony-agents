from types import SimpleNamespace

import pytest

from compony_agents.settings import Settings
from compony_agents.subagents import registry
from compony_agents.subagents.registry import BUSINESSES, enabled_businesses
from compony_agents.subagents.resume import business

REQUIRED_SURFACE = [
    "NAME",
    "DESCRIPTION",
    "SUBAGENTS",  # the single declaration; the two views below are derived from it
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


def test_resume_registers_async_only() -> None:
    workflow_ids = set(business.WORKFLOW_SUBAGENTS)
    assistant_ids = {spec["graph_id"] for spec in business.ASYNC_ASSISTANTS}

    assert workflow_ids == set()
    assert assistant_ids == {"resume.pdf_parse", "resume.batch_parse"}
    assert [module.NAME for module in registry.synchronous_businesses([business])] == []
    assert business.MCP_SERVER == "resume"


def test_resume_async_specs_point_at_protocol_server(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("RESUME_PROTOCOL_URL", "PROTOCOL_SHARED_URL"):
        monkeypatch.delenv(var, raising=False)
    settings = Settings(_env_file=None, agent_protocol_url="http://agent-server:2024")
    specs = business.async_subagents(settings)

    assert {spec["url"] for spec in specs} == {"http://agent-server:2024"}
    assert {spec["graph_id"] for spec in specs} == {"resume.pdf_parse", "resume.batch_parse"}

    secure = Settings(
        _env_file=None,
        agent_protocol_url="http://agent-server:2024",
        protocol_api_key="k",
    )
    assert business.async_subagents(secure)[0]["headers"] == {"Authorization": "Bearer k"}

    # Per-business endpoint wins: two businesses on two servers never clobber
    # each other (the single-AGENT_PROTOCOL_URL multi-business bug).
    monkeypatch.setenv("RESUME_PROTOCOL_URL", "http://resume-agent:2025")
    split = business.async_subagents(
        Settings(_env_file=None, agent_protocol_url="http://talent-agent:2024")
    )
    assert {spec["url"] for spec in split} == {"http://resume-agent:2025"}

    # No URL configured -> ASGI/co-deploy semantics (omit url) instead of broken HTTP.
    monkeypatch.delenv("RESUME_PROTOCOL_URL")
    bare = business.async_subagents(
        Settings(_env_file=None, agent_protocol_url="", protocol_api_key="")
    )
    assert all("url" not in spec for spec in bare)


def test_resume_mcp_declaration_is_code_side(monkeypatch: pytest.MonkeyPatch) -> None:
    assert business.MCP_SERVER == "resume"
    monkeypatch.setenv("RESUME_MCP_URL", "http://x/mcp")
    settings = Settings(_env_file=None, litellm_master_key="k")
    config = business.mcp_connection(settings)
    assert config["transport"] == "streamable_http"
    assert config["url"] == "http://x/mcp"
    assert config["headers"] == {"x-litellm-api-key": "Bearer k"}


def test_protocol_businesses_supports_multi_tenant_selection() -> None:
    from compony_agents.subagents.registry import protocol_businesses

    # Multi-tenant: '*' (or explicit ids) hosts several businesses on one instance.
    selected = protocol_businesses(
        SimpleNamespace(protocol_businesses="resume", protocol_business="")
    )
    assert [module.NAME for module in selected] == ["resume"]
    everything = protocol_businesses(SimpleNamespace(protocol_businesses="*", protocol_business=""))
    assert {module.NAME for module in everything} == set(BUSINESSES)

    # Legacy PROTOCOL_BUSINESS keeps working when PROTOCOL_BUSINESSES is unset.
    legacy = protocol_businesses(
        SimpleNamespace(protocol_businesses="", protocol_business="resume")
    )
    assert [module.NAME for module in legacy] == ["resume"]

    with pytest.raises(RuntimeError, match="Unknown business"):
        protocol_businesses(SimpleNamespace(protocol_businesses="ghost", protocol_business=""))


def test_protocol_businesses_excludes_sync_businesses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from compony_agents.subagents.registry import protocol_businesses
    from compony_agents.subagents.spec import SubagentSpec

    sync = SimpleNamespace(
        NAME="sync",
        SUBAGENTS=[SubagentSpec(name="inline", description="Sync.", mode="agent")],
    )
    async_business = SimpleNamespace(
        NAME="async",
        SUBAGENTS=[
            SubagentSpec(name="job", description="Async.", mode="workflow", background=True)
        ],
    )
    monkeypatch.setattr(registry, "BUSINESSES", {"async": async_business, "sync": sync})

    selected = protocol_businesses(SimpleNamespace(protocol_businesses="*", protocol_business=""))
    assert selected == [async_business]

    with pytest.raises(RuntimeError, match="only async businesses"):
        protocol_businesses(SimpleNamespace(protocol_businesses="sync", protocol_business=""))


def test_registry_module_is_the_single_integration_point() -> None:
    # The supervisor only knows businesses through this registry.
    assert registry.BUSINESSES["resume"] is business


def test_validate_business_services_accepts_a_well_formed_declaration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RESUME_MCP_URL", "http://litellm:4000/resume_mcp/mcp")
    registry.validate_business_services([business], Settings(_env_file=None))


@pytest.mark.parametrize(
    "bad_url",
    [
        "",  # explicitly blanked out
        "localhost:4000/mcp",  # no scheme: resolves to an empty host at request time
        "ftp://host/mcp",  # not an MCP transport
    ],
)
def test_validate_business_services_rejects_an_unusable_mcp_endpoint(
    monkeypatch: pytest.MonkeyPatch, bad_url: str
) -> None:
    """The check must be falsifiable.

    An "is it non-empty" test can never fire while the business ships a development
    default, so the platform validates the resolved endpoint's shape instead.
    """
    monkeypatch.setenv("RESUME_MCP_URL", bad_url)
    expected = "is not configured" if not bad_url else "not an absolute http"

    with pytest.raises(RuntimeError, match=expected):
        registry.validate_business_services([business], Settings(_env_file=None))


def test_validate_business_services_checks_the_subagent_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from compony_agents.subagents.spec import SubagentSpec

    monkeypatch.setenv("RESUME_MCP_URL", "http://litellm:4000/mcp")
    broken = SimpleNamespace(
        NAME="resume",
        MCP_SERVER="",
        SUBAGENTS=[
            SubagentSpec(name="a", description="first"),
            SubagentSpec(name="a", description="second"),
        ],
    )

    with pytest.raises(ValueError, match="declared twice"):
        registry.validate_business_services([broken], Settings(_env_file=None))


def test_legacy_protocol_business_is_deprecated_but_works(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    with caplog.at_level(logging.WARNING, logger="compony_agents.subagents.registry"):
        selected = registry.protocol_businesses(
            SimpleNamespace(protocol_businesses="", protocol_business="resume")
        )

    assert [module.NAME for module in selected] == ["resume"]
    assert "PROTOCOL_BUSINESS=resume is deprecated" in caplog.text

    # PROTOCOL_BUSINESSES silences it.
    caplog.clear()
    registry.protocol_businesses(
        SimpleNamespace(protocol_businesses="resume", protocol_business="")
    )
    assert caplog.text == ""
