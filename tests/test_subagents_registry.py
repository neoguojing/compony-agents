from types import SimpleNamespace

import pytest
from deepagents import AsyncSubAgent

from compony_agents.settings import Settings
from compony_agents.subagents import registry
from compony_agents.subagents.business import Business
from compony_agents.subagents.resume.business import ResumeBusiness

REQUIRED_SURFACE = [
    "name",
    "description",
    "subagents",
    "async_subagents",
    "is_async",
    "tools",
    "create_subagents",
    "create_async_subagents",
]


def test_every_registered_business_exposes_the_full_surface() -> None:
    factory = registry.BUSINESS_REGISTRY
    for name, business in factory.businesses.items():
        assert isinstance(business, Business), f"{name} must be a Business subclass instance"
        for attribute in REQUIRED_SURFACE:
            assert hasattr(business, attribute), f"{name} missing {attribute}"


def test_enabled_businesses_defaults_to_all_and_filters_explicitly() -> None:
    factory = registry.BUSINESS_REGISTRY
    settings = SimpleNamespace(enabled_subagents="*")
    assert factory.enabled_businesses(settings) == list(factory.businesses.values())

    selected = factory.enabled_businesses(SimpleNamespace(enabled_subagents="resume"))
    assert [business.name for business in selected] == ["resume"]


def test_enabled_businesses_rejects_unknown_ids() -> None:
    with pytest.raises(LookupError, match="Unknown business"):
        registry.BUSINESS_REGISTRY.enabled_businesses(SimpleNamespace(enabled_subagents="ghost"))


def test_resume_registers_async_only() -> None:
    resume = ResumeBusiness()
    assert resume.subagents == ()
    assert [entry["name"] for entry in resume.async_subagents] == ["resume-async-pdf-parse"]
    assert {entry["graph_id"] for entry in resume.async_subagents} == {"resume.pdf_parse"}
    resume.validate()
    assert resume.is_async is True
    assert registry.BUSINESS_REGISTRY.synchronous_businesses([resume]) == []


def test_registry_resolves_protocol_transport_for_async_subagents(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("RESUME_PROTOCOL_URL", raising=False)
    factory = registry.BUSINESS_REGISTRY
    resume = ResumeBusiness()

    # Business itself only declares native specs; no protocol detail leaks in.
    assert resume.create_async_subagents() == list(resume.async_subagents)

    settings = Settings(_env_file=None, agent_protocol_url="http://agent-server:2024")
    specs = factory.aggregate_async_subagents([resume], settings)

    assert {spec["url"] for spec in specs} == {"http://agent-server:2024"}
    assert {spec["graph_id"] for spec in specs} == {"resume.pdf_parse"}

    secure = Settings(
        _env_file=None,
        agent_protocol_url="http://agent-server:2024",
        protocol_api_key="k",
    )
    assert factory.aggregate_async_subagents([resume], secure)[0]["headers"] == {
        "Authorization": "Bearer k"
    }

    # Per-business endpoint wins: two businesses on two servers never clobber
    # each other (the single-AGENT_PROTOCOL_URL multi-business bug).
    monkeypatch.setenv("RESUME_PROTOCOL_URL", "http://resume-agent:2025")
    split = factory.aggregate_async_subagents(
        [resume],
        Settings(_env_file=None, agent_protocol_url="http://talent-agent:2024"),
    )
    assert {spec["url"] for spec in split} == {"http://resume-agent:2025"}

    # No URL configured -> ASGI/co-deploy semantics (omit url) instead of broken HTTP.
    monkeypatch.delenv("RESUME_PROTOCOL_URL")
    bare = factory.aggregate_async_subagents(
        [resume],
        Settings(_env_file=None, agent_protocol_url="", protocol_api_key=""),
    )
    assert all("url" not in spec for spec in bare)


def test_registry_respects_declared_transport_and_native_fields() -> None:
    class CustomBusiness(Business):
        name = "custom"
        description = "Custom."
        async_subagents = (
            AsyncSubAgent(
                name="custom-remote",
                description="Remote job.",
                graph_id="custom.remote",
                url="http://declared:2024",
                headers={"X-Tenant": "custom"},
                mode="fork",
                update_strategy="enqueue",
                webhook="https://hooks.test/done",
                notify_parent=False,
            ),
            AsyncSubAgent(
                name="custom-local",
                description="In-process job.",
                graph_id="custom.local",
                url="",
            ),
        )

    factory = registry.BusinessRegistry((CustomBusiness,))
    settings = Settings(
        _env_file=None,
        agent_protocol_url="http://protocol:2024",
        protocol_api_key="k",
    )
    remote, local = factory.aggregate_async_subagents([CustomBusiness()], settings)

    assert remote["url"] == "http://declared:2024"
    assert remote["headers"] == {"Authorization": "Bearer k", "X-Tenant": "custom"}
    assert remote["mode"] == "fork"
    assert remote["update_strategy"] == "enqueue"
    assert remote["webhook"] == "https://hooks.test/done"
    assert remote["notify_parent"] is False
    assert "url" not in local  # explicit "" forces in-process ASGI transport
    assert local["headers"] == {"Authorization": "Bearer k"}


def test_registry_factory_instantiates_and_rejects_broken_registrations() -> None:
    class One(Business):
        name = "one"
        description = "One."

    class Duplicate(Business):
        name = "one"
        description = "Duplicate."

    class MissingName(Business):
        description = "No id."

    factory = registry.BusinessRegistry((One,))
    assert factory.names == ["one"]
    assert isinstance(factory.get("one"), One)
    with pytest.raises(LookupError, match="Unknown business"):
        factory.get("ghost")
    with pytest.raises(ValueError, match="registered twice"):
        registry.BusinessRegistry((One, Duplicate))
    with pytest.raises(ValueError, match="empty name"):
        registry.BusinessRegistry((MissingName,))


def test_registry_factory_aggregates_business_created_subagents() -> None:
    class SyncBusiness(Business):
        name = "sync"
        description = "Sync."
        subagents = (
            {
                "name": "advisor",
                "description": "Answers.",
                "system_prompt": "Answer.",
            },
        )

        def create_subagents(
            self,
            model: object,
            *,
            checkpointer: object = None,
        ) -> list:
            self.received_checkpointer = checkpointer
            return [{"name": "advisor", "description": "Answers."}]

    class AsyncBusiness(Business):
        name = "async"
        description = "Async."
        async_subagents = (
            AsyncSubAgent(name="async-job", description="Job.", graph_id="async.job"),
        )

    settings = SimpleNamespace(enabled_subagents="*")
    factory = registry.BusinessRegistry((SyncBusiness, AsyncBusiness))
    businesses = factory.enabled_businesses(settings)
    sync_businesses = factory.synchronous_businesses(businesses)
    async_businesses = factory.asynchronous_businesses(businesses)
    checkpointer = object()

    assert factory.names == ["async", "sync"]
    assert [business.name for business in sync_businesses] == ["sync"]
    assert [business.name for business in async_businesses] == ["async"]
    assert factory.aggregate_sync_subagents(
        sync_businesses,
        object(),  # type: ignore[arg-type]
        checkpointer=checkpointer,  # type: ignore[arg-type]
    ) == [{"name": "advisor", "description": "Answers."}]
    assert factory.get("sync").received_checkpointer is checkpointer
    assert factory.aggregate_async_subagents(
        businesses, Settings(_env_file=None, agent_protocol_url="")
    ) == [{"name": "async-job", "description": "Job.", "graph_id": "async.job"}]


def test_registry_factory_rejects_duplicate_async_subagent_names() -> None:
    class AsyncOne(Business):
        name = "one"
        description = "One."
        async_subagents = (AsyncSubAgent(name="shared", description="One.", graph_id="one.job"),)

    class AsyncTwo(Business):
        name = "two"
        description = "Two."
        async_subagents = (AsyncSubAgent(name="shared", description="Two.", graph_id="two.job"),)

    factory = registry.BusinessRegistry((AsyncOne, AsyncTwo))
    businesses = list(factory.businesses.values())

    with pytest.raises(ValueError, match="Subagent names must be unique"):
        factory.aggregate_async_subagents(businesses, Settings(_env_file=None))


def test_assemble_supervisor_validates_business_contracts() -> None:
    class BrokenBusiness(Business):
        name = "resume"
        description = "Broken."
        subagents = (
            {"name": "a", "description": "first", "system_prompt": "x"},
            {"name": "a", "description": "second", "system_prompt": "x"},
        )

    factory = registry.BusinessRegistry((BrokenBusiness,))
    with pytest.raises(ValueError, match="duplicate subagent names"):
        factory.assemble_supervisor(Settings(_env_file=None), object())  # type: ignore[arg-type]


def test_registry_resolves_webhook_for_declared_subagents(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("RESUME_WEBHOOK_URL", raising=False)
    factory = registry.BUSINESS_REGISTRY
    resume = ResumeBusiness()

    settings = Settings(
        _env_file=None,
        agent_protocol_url="",
        agent_webhook_url="http://api:8000/api/webhooks/agent-run",
    )
    specs = factory.aggregate_async_subagents([resume], settings)
    assert specs[0]["webhook"] == "http://api:8000/api/webhooks/agent-run"

    monkeypatch.setenv("RESUME_WEBHOOK_URL", "http://resume-hook/cb")
    overridden = factory.aggregate_async_subagents(
        [resume],
        Settings(
            _env_file=None,
            agent_protocol_url="",
            agent_webhook_url="http://api:8000/api/webhooks/agent-run",
        ),
    )
    assert overridden[0]["webhook"] == "http://resume-hook/cb"
