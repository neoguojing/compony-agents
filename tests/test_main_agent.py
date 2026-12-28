import pytest
from langchain.agents.middleware import AgentMiddleware

from compony_agents import main_agent
from compony_agents.middleware import LoggingMiddleware
from compony_agents.settings import Settings
from compony_agents.subagents import registry as subagent_registry
from compony_agents.subagents.business import Business


class _FakeBusiness(Business):
    name = "fake"
    description = "Fake business."

    def __init__(
        self,
        name: str,
        *,
        created_subagents: list | None = None,
        async_specs: list | None = None,
    ) -> None:
        self.name = name
        self.description = f"{name} business."
        self.subagents = ()
        self.async_subagents = tuple(async_specs or ())
        self._created_subagents = list(created_subagents or [])
        self._async_specs = list(async_specs or ())

    def create_subagents(
        self,
        model: object,
        *,
        checkpointer: object = None,
    ) -> list:
        return list(self._created_subagents)

    def create_async_subagents(self) -> list:
        return list(self._async_specs)


def _fake_business(
    name: str,
    *,
    created_subagents: list | None = None,
    async_specs: list | None = None,
) -> _FakeBusiness:
    return _FakeBusiness(name, created_subagents=created_subagents, async_specs=async_specs)


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "database_url": "",
        "litellm_master_key": "test-key",
        "openai_base_url": "http://localhost/v1",
        "openai_model": "test-model",
        "agent_protocol_url": "",
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _patch_supervisor(
    monkeypatch: pytest.MonkeyPatch,
    *,
    settings: Settings | None = None,
    businesses: list | None = None,
) -> dict:
    captured: dict[str, object] = {}
    monkeypatch.setattr(main_agent, "get_settings", lambda: settings or _settings())
    monkeypatch.setattr(main_agent, "create_chat_model", lambda _settings: "model")
    monkeypatch.setattr(
        main_agent,
        "create_deep_agent",
        lambda **kwargs: captured.update(kwargs) or "compiled-main-graph",
    )
    factory = subagent_registry.BusinessRegistry.from_businesses(
        {business.name: business for business in (businesses or [])}
    )
    monkeypatch.setattr(main_agent, "get_registry", lambda: factory)
    return captured


def test_create_main_graph_builds_generic_supervisor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subagents = [{"name": "billing", "description": "Billing specialist"}]
    business = _fake_business("billing", created_subagents=subagents)
    captured = _patch_supervisor(monkeypatch, businesses=[business])

    main_tools = [object()]
    graph = main_agent.create_main_graph(tools=main_tools)

    assert graph == "compiled-main-graph"
    assert captured["name"] == "main_agent"
    assert captured["tools"] == main_tools
    assert captured["subagents"] == subagents
    middleware = captured["middleware"]
    assert len(middleware) == 1
    assert isinstance(middleware[0], LoggingMiddleware)
    assert "general-purpose main agent and supervisor" in captured["system_prompt"]


def test_create_main_graph_merges_async_subagent_specs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async_spec = {
        "name": "billing-async-worker",
        "description": "Background billing job",
        "graph_id": "billing.heavy",
        "url": "http://agent-server:2024",
    }
    business = _fake_business("billing", async_specs=[async_spec])
    captured = _patch_supervisor(monkeypatch, businesses=[business])

    main_agent.create_main_graph()

    assert captured["subagents"] == [async_spec]


def test_create_main_graph_requires_unique_subagent_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_supervisor(
        monkeypatch,
        businesses=[
            _fake_business(
                "billing",
                created_subagents=[
                    {"name": "billing", "description": "first"},
                    {"name": "billing", "description": "second"},
                ],
            )
        ],
    )

    with pytest.raises(ValueError, match="unique"):
        main_agent.create_main_graph()


def test_create_main_graph_aggregates_multiple_businesses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = _patch_supervisor(
        monkeypatch,
        businesses=[
            _fake_business(
                "billing",
                created_subagents=[{"name": "billing", "description": "Billing"}],
            ),
            _fake_business(
                "shipping",
                created_subagents=[{"name": "shipping", "description": "Shipping"}],
            ),
        ],
    )

    main_agent.create_main_graph()

    assert [entry["name"] for entry in captured["subagents"]] == ["billing", "shipping"]


def test_create_main_graph_appends_logging_after_custom_middleware(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class CustomMiddleware(AgentMiddleware):
        pass

    custom = CustomMiddleware()
    captured = _patch_supervisor(monkeypatch, businesses=[_fake_business("billing")])

    main_agent.create_main_graph(middleware=[custom])

    middleware = captured["middleware"]
    assert middleware[0] is custom
    assert isinstance(middleware[-1], LoggingMiddleware)
