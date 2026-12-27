from types import SimpleNamespace

import pytest

from compony_agents.settings import Settings
from compony_agents.subagents import registry
from compony_agents.subagents.business import Business
from compony_agents.subagents.registry import BUSINESSES, enabled_businesses
from compony_agents.subagents.resume.business import ResumeBusiness
from compony_agents.subagents.spec import SubagentSpec

REQUIRED_SURFACE = [
    "name",
    "description",
    "subagents",
    "subagent_specs",
    "workflow_map",
    "async_assistants",
    "is_async",
    "mcp_server",
    "mcp_tools",
    "mcp_connection",
    "tools",
    "workflow_subagents",
    "task_handlers",
    "async_subagents",
    "build_mcp_server",
]


def test_every_registered_business_exposes_the_full_surface() -> None:
    for name, business in BUSINESSES.items():
        assert isinstance(business, Business), f"{name} must be a Business subclass instance"
        for attribute in REQUIRED_SURFACE:
            assert hasattr(business, attribute), f"{name} missing {attribute}"


def test_enabled_businesses_defaults_to_all_and_filters_explicitly() -> None:
    settings = SimpleNamespace(enabled_subagents="*")
    assert enabled_businesses(settings) == list(BUSINESSES.values())

    selected = enabled_businesses(SimpleNamespace(enabled_subagents="resume"))
    assert [business.name for business in selected] == ["resume"]


def test_enabled_businesses_rejects_unknown_ids() -> None:
    with pytest.raises(LookupError, match="Unknown business"):
        enabled_businesses(SimpleNamespace(enabled_subagents="ghost"))


def test_resume_registers_async_only() -> None:
    resume = ResumeBusiness()
    workflow_ids = set(resume.workflow_map)
    assistant_ids = {spec["graph_id"] for spec in resume.async_assistants}

    assert workflow_ids == set()
    assert assistant_ids == {"resume.pdf_parse"}
    assert resume.is_async is True
    assert registry.synchronous_businesses([resume]) == []
    assert resume.mcp_server == "resume"


def test_resume_async_specs_point_at_protocol_server(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("RESUME_PROTOCOL_URL", "PROTOCOL_SHARED_URL"):
        monkeypatch.delenv(var, raising=False)
    resume = ResumeBusiness()
    settings = Settings(_env_file=None, agent_protocol_url="http://agent-server:2024")
    specs = resume.async_subagents(settings)

    assert {spec["url"] for spec in specs} == {"http://agent-server:2024"}
    assert {spec["graph_id"] for spec in specs} == {"resume.pdf_parse"}

    secure = Settings(
        _env_file=None,
        agent_protocol_url="http://agent-server:2024",
        protocol_api_key="k",
    )
    assert resume.async_subagents(secure)[0]["headers"] == {"Authorization": "Bearer k"}

    # Per-business endpoint wins: two businesses on two servers never clobber
    # each other (the single-AGENT_PROTOCOL_URL multi-business bug).
    monkeypatch.setenv("RESUME_PROTOCOL_URL", "http://resume-agent:2025")
    split = resume.async_subagents(
        Settings(_env_file=None, agent_protocol_url="http://talent-agent:2024")
    )
    assert {spec["url"] for spec in split} == {"http://resume-agent:2025"}

    # No URL configured -> ASGI/co-deploy semantics (omit url) instead of broken HTTP.
    monkeypatch.delenv("RESUME_PROTOCOL_URL")
    bare = resume.async_subagents(
        Settings(_env_file=None, agent_protocol_url="", protocol_api_key="")
    )
    assert all("url" not in spec for spec in bare)


def test_resume_mcp_declaration_is_code_side(monkeypatch: pytest.MonkeyPatch) -> None:
    resume = ResumeBusiness()
    assert resume.mcp_server == "resume"
    monkeypatch.setenv("RESUME_MCP_URL", "http://x/mcp")
    settings = Settings(_env_file=None, litellm_master_key="k")
    config = resume.mcp_connection(settings)
    assert config == {
        "mcpServers": {
            "resume": {
                "url": "http://x/mcp",
                "headers": {"x-litellm-api-key": "Bearer k"},
            }
        }
    }


def test_protocol_businesses_supports_multi_tenant_selection() -> None:
    from compony_agents.subagents.registry import protocol_businesses

    # Multi-tenant: '*' (or explicit ids) hosts several businesses on one instance.
    selected = protocol_businesses(
        SimpleNamespace(protocol_businesses="resume", protocol_business="")
    )
    assert [business.name for business in selected] == ["resume"]
    everything = protocol_businesses(SimpleNamespace(protocol_businesses="*", protocol_business=""))
    assert {business.name for business in everything} == set(BUSINESSES)

    # Legacy PROTOCOL_BUSINESS keeps working when PROTOCOL_BUSINESSES is unset.
    legacy = protocol_businesses(
        SimpleNamespace(protocol_businesses="", protocol_business="resume")
    )
    assert [business.name for business in legacy] == ["resume"]

    with pytest.raises(RuntimeError, match="Unknown business"):
        protocol_businesses(SimpleNamespace(protocol_businesses="ghost", protocol_business=""))


def test_protocol_businesses_excludes_sync_businesses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from compony_agents.subagents.registry import protocol_businesses

    class SyncBusiness(Business):
        name = "sync"
        description = "Sync."
        subagents = (SubagentSpec(name="inline", description="Sync.", mode="agent"),)

    class AsyncBusiness(Business):
        name = "async"
        description = "Async."
        subagents = (
            SubagentSpec(name="job", description="Async.", mode="workflow", background=True),
        )

    sync_business = SyncBusiness()
    async_business = AsyncBusiness()
    monkeypatch.setattr(
        registry,
        "BUSINESSES",
        {"async": async_business, "sync": sync_business},
    )

    selected = protocol_businesses(SimpleNamespace(protocol_businesses="*", protocol_business=""))
    assert selected == [async_business]

    with pytest.raises(RuntimeError, match="only async businesses"):
        protocol_businesses(SimpleNamespace(protocol_businesses="sync", protocol_business=""))


def test_registry_module_is_the_single_integration_point() -> None:
    # The supervisor only knows businesses through this registry.
    registered = registry.BUSINESSES["resume"]
    assert isinstance(registered, ResumeBusiness)
    assert registered.name == "resume"


def test_validate_business_services_accepts_a_well_formed_declaration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RESUME_MCP_URL", "http://litellm:4000/resume_mcp/mcp")
    registry.validate_business_services([ResumeBusiness()], Settings(_env_file=None))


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
        registry.validate_business_services([ResumeBusiness()], Settings(_env_file=None))


def test_validate_business_services_checks_the_subagent_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RESUME_MCP_URL", "http://litellm:4000/mcp")

    class BrokenBusiness(Business):
        name = "resume"
        description = "Broken."
        mcp_server = ""
        subagents = (
            SubagentSpec(name="a", description="first"),
            SubagentSpec(name="a", description="second"),
        )

    with pytest.raises(ValueError, match="declared twice"):
        registry.validate_business_services([BrokenBusiness()], Settings(_env_file=None))


def test_legacy_protocol_business_is_deprecated_but_works(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    with caplog.at_level(logging.WARNING, logger="compony_agents.subagents.registry"):
        selected = registry.protocol_businesses(
            SimpleNamespace(protocol_businesses="", protocol_business="resume")
        )

    assert [business.name for business in selected] == ["resume"]
    assert "PROTOCOL_BUSINESS=resume is deprecated" in caplog.text

    # PROTOCOL_BUSINESSES silences it.
    caplog.clear()
    registry.protocol_businesses(
        SimpleNamespace(protocol_businesses="resume", protocol_business="")
    )
    assert caplog.text == ""
