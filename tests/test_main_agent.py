from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain_core.runnables import RunnableLambda

from compony_agents.agents import main_agent, runtime
from compony_agents.subagents.business import Business


def test_create_domain_subagents_isolates_tools_and_loads_agent_context(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_dir = tmp_path / "domains"
    billing_dir = config_dir / "billing"
    skills_dir = billing_dir / "skills" / "invoice_review"
    skills_dir.mkdir(parents=True)
    (billing_dir / "agent.md").write_text(
        "Handles invoice and billing questions.", encoding="utf-8"
    )
    (skills_dir / "SKILL.md").write_text("Review invoice details.", encoding="utf-8")
    support_dir = config_dir / "shipping"
    support_dir.mkdir()
    (support_dir / "agent.md").write_text("Handles customer requests.", encoding="utf-8")

    memory_dir = tmp_path / "memory"
    memory_file = memory_dir / "billing" / "AGENTS.md"
    memory_file.parent.mkdir(parents=True)
    memory_file.write_text("Billing-specific guidance.", encoding="utf-8")

    billing_tools = [object()]
    resume_parser = {"name": "resume_parser", "description": "Parse resumes"}
    received_tools: dict[str, object] = {}
    received_subagents: dict[str, object] = {}
    monkeypatch.setattr(
        runtime,
        "get_settings",
        lambda: SimpleNamespace(agent_config_dir=config_dir, agent_memory_dir=memory_dir),
    )

    def create_domain_agent(
        domain: str,
        *,
        config_dir: Path,
        tools: object,
        additional_subagents: object,
    ) -> RunnableLambda:
        received_tools[domain] = tools
        received_subagents[domain] = additional_subagents
        return RunnableLambda(lambda state: state)

    monkeypatch.setattr(runtime, "create_domain_agent", create_domain_agent)

    subagents = runtime.create_domain_subagents(
        config_dir=config_dir,
        tools_by_domain={"billing": billing_tools},
        subagents_by_domain={"billing": [resume_parser]},
    )
    billing = next(agent for agent in subagents if agent["name"] == "billing")
    result = billing["runnable"].invoke({"messages": [{"role": "user", "content": "Review this"}]})

    assert {agent["name"] for agent in subagents} == {"billing", "shipping"}
    assert billing["description"] == "Handles invoice and billing questions."
    assert received_tools == {"billing": billing_tools, "shipping": None}
    assert received_subagents == {"billing": [resume_parser], "shipping": None}
    assert result["files"]["/skills/invoice_review/SKILL.md"]["content"] == (
        "Review invoice details."
    )
    assert result["files"]["/memory/AGENTS.md"]["content"] == "Billing-specific guidance."


async def test_with_agent_files_uses_async_agent_path() -> None:
    from compony_agents.agents.runtime import _with_agent_files

    class AsyncOnlyAgent:
        async def ainvoke(self, state: dict, config: object = None) -> dict:
            return {**state, "answered": True}

        def invoke(self, state: dict, config: object = None) -> dict:
            raise AssertionError("awaiting must use ainvoke, not the sync branch")

    files = {"/memory/AGENTS.md": {"content": "guidance", "encoding": "utf-8"}}
    runnable = _with_agent_files(AsyncOnlyAgent(), files)

    result = await runnable.ainvoke({"messages": [], "files": {}})

    assert result["answered"] is True
    assert result["files"]["/memory/AGENTS.md"]["content"] == "guidance"


def test_create_domain_subagents_rejects_tools_for_unknown_domains(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_dir = tmp_path / "domains"
    (config_dir / "billing").mkdir(parents=True)
    (config_dir / "billing" / "agent.md").write_text("Billing.", encoding="utf-8")
    monkeypatch.setattr(
        runtime,
        "get_settings",
        lambda: SimpleNamespace(agent_config_dir=config_dir, agent_memory_dir=tmp_path),
    )

    with pytest.raises(LookupError, match="unknown"):
        runtime.create_domain_subagents(config_dir=config_dir, tools_by_domain={"unknown": []})


def test_create_domain_agent_registers_compiled_domain_subagents(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_dir = tmp_path / "domains"
    resume_dir = config_dir / "resume"
    skills_dir = resume_dir / "skills" / "recruiter-memory"
    skills_dir.mkdir(parents=True)
    (resume_dir / "agent.md").write_text("Resume specialist.", encoding="utf-8")
    (skills_dir / "SKILL.md").write_text("Use resume memory tools.", encoding="utf-8")
    child = {"name": "resume_parser", "description": "Parse one resume"}
    captured: dict[str, object] = {}
    monkeypatch.setattr(
        runtime,
        "get_settings",
        lambda: SimpleNamespace(
            agent_config_dir=config_dir,
            agent_memory_dir=tmp_path / "memory",
            litellm_master_key="test-key",
            openai_base_url="http://localhost/v1",
            openai_model="test-model",
        ),
    )
    monkeypatch.setattr(runtime, "ChatOpenAI", lambda **_: "model")
    monkeypatch.setattr(
        runtime,
        "create_deep_agent",
        lambda **kwargs: captured.update(kwargs) or "compiled-domain-agent",
    )

    agent = runtime.create_domain_agent("resume", additional_subagents=[child])

    assert agent == "compiled-domain-agent"
    assert captured["subagents"] == [child]
    assert captured["skills"] == ["/skills/recruiter-memory/"]


def test_create_domain_subagents_rejects_enabled_domain_without_configuration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_dir = tmp_path / "domains"
    monkeypatch.setattr(
        runtime,
        "get_settings",
        lambda: SimpleNamespace(agent_config_dir=config_dir, agent_memory_dir=tmp_path),
    )

    with pytest.raises(LookupError, match="enabled domain"):
        runtime.create_domain_subagents(config_dir=config_dir, enabled_domains=["resume"])


class _FakeBusiness(Business):
    name = "fake"
    description = "Fake business."

    def __init__(
        self,
        name: str,
        *,
        business_tools: list | None = None,
        workflows: list | None = None,
        async_specs: list | None = None,
        subagents: list | None = None,
    ) -> None:
        self.name = name
        self.description = f"{name} business."
        self.subagents = tuple(subagents or ())
        self._business_tools = list(business_tools or [])
        self._workflows = list(workflows or [])
        self._async_specs = list(async_specs or [])

    def tools(self, settings: object) -> list:
        return list(self._business_tools)

    def workflow_subagents(self, model: object, *, checkpointer: object = None) -> list:
        return list(self._workflows)

    def async_subagents(self, settings: object) -> list:
        return list(self._async_specs)


def _fake_business(
    name: str,
    *,
    business_tools: list | None = None,
    workflows: list | None = None,
    async_specs: list | None = None,
    subagents: list | None = None,
) -> _FakeBusiness:
    return _FakeBusiness(
        name,
        business_tools=business_tools,
        workflows=workflows,
        async_specs=async_specs,
        subagents=subagents,
    )


def _patch_supervisor(monkeypatch: pytest.MonkeyPatch, settings: SimpleNamespace) -> dict:
    captured: dict[str, object] = {}
    monkeypatch.setattr(main_agent, "get_settings", lambda: settings)
    monkeypatch.setattr(main_agent, "load_agent", lambda *_: None)
    monkeypatch.setattr(main_agent, "ChatOpenAI", lambda **_: "model")
    monkeypatch.setattr(
        main_agent,
        "create_deep_agent",
        lambda **kwargs: captured.update(kwargs) or "compiled-main-graph",
    )
    return captured


def test_create_main_graph_builds_generic_supervisor(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = SimpleNamespace(
        agui_agent_domain="billing",
        agent_config_dir=tmp_path,
        litellm_master_key="test-key",
        openai_base_url="http://localhost/v1",
        openai_model="test-model",
        database_url="",
    )
    billing_tools = [object()]
    domain_subagents = [{"name": "billing", "description": "Billing specialist"}]
    captured = _patch_supervisor(monkeypatch, settings)
    monkeypatch.setattr(main_agent, "create_domain_subagents", lambda **_: domain_subagents)
    monkeypatch.setattr(
        main_agent,
        "enabled_businesses",
        lambda _settings: [_fake_business("billing", business_tools=billing_tools)],
    )

    main_tools = [object()]
    graph = main_agent.create_main_graph(
        domain_tools={"billing": [object()]},
        tools=main_tools,
    )

    assert graph == "compiled-main-graph"
    assert captured["name"] == "main_agent"
    assert captured["tools"] == main_tools
    assert captured["subagents"] == domain_subagents
    assert captured["middleware"] == []
    assert "general-purpose main agent and supervisor" in captured["system_prompt"]
    assert "`billing` specialist as a starting point" in captured["system_prompt"]


def test_create_main_graph_merges_async_subagent_specs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = SimpleNamespace(
        agui_agent_domain="",
        agent_config_dir=tmp_path,
        litellm_master_key="test-key",
        openai_base_url="http://localhost/v1",
        openai_model="test-model",
        database_url="",
    )
    async_spec = {
        "name": "billing-async-worker",
        "description": "Background billing job",
        "graph_id": "billing.heavy",
        "url": "http://agent-server:2024",
    }
    captured = _patch_supervisor(monkeypatch, settings)
    monkeypatch.setattr(
        main_agent,
        "create_domain_subagents",
        lambda **kwargs: captured.update(kwargs) or [],
    )
    from compony_agents.subagents.spec import SubagentSpec

    monkeypatch.setattr(
        main_agent,
        "enabled_businesses",
        lambda _settings: [
            _fake_business(
                "billing",
                async_specs=[async_spec],
                subagents=[
                    SubagentSpec(
                        name="worker",
                        description="Background billing job",
                        mode="workflow",
                        background=True,
                        graph_id="billing.heavy",
                    )
                ],
            )
        ],
    )

    main_agent.create_main_graph()

    assert captured["subagents"] == [async_spec]
    assert captured["enabled_domains"] == []
    assert captured["tools_by_domain"] == {}
    assert "start_async_task" in captured["system_prompt"]


def test_create_main_graph_registers_business_workflows_under_domain(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = SimpleNamespace(
        agui_agent_domain="resume",
        agent_config_dir=tmp_path,
        litellm_master_key="test-key",
        openai_base_url="http://localhost/v1",
        openai_model="test-model",
        database_url="",
    )
    resume_workflows = [
        {"name": "resume_parser", "description": "Parse one resume"},
    ]
    resume_domain = {"name": "resume", "description": "Resume domain"}
    captured = _patch_supervisor(monkeypatch, settings)
    business_tools = [object()]
    monkeypatch.setattr(
        main_agent,
        "enabled_businesses",
        lambda _settings: [
            _fake_business("resume", business_tools=business_tools, workflows=resume_workflows)
        ],
    )
    monkeypatch.setattr(
        main_agent,
        "create_domain_subagents",
        lambda **kwargs: captured.update(kwargs) or [resume_domain],
    )

    main_agent.create_main_graph()

    assert captured["subagents_by_domain"] == {"resume": resume_workflows}
    assert captured["tools_by_domain"] == {"resume": business_tools}
    assert captured["enabled_domains"] == ["resume"]


def test_create_main_graph_rejects_disabled_domain(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = SimpleNamespace(
        agui_agent_domain="ghost",
        agent_config_dir=tmp_path,
        litellm_master_key="test-key",
        openai_base_url="http://localhost/v1",
        openai_model="test-model",
        database_url="",
    )
    _patch_supervisor(monkeypatch, settings)
    monkeypatch.setattr(
        main_agent, "enabled_businesses", lambda _settings: [_fake_business("resume")]
    )

    with pytest.raises(LookupError, match="not an enabled synchronous business"):
        main_agent.create_main_graph(domain="ghost")


def test_create_main_graph_ignores_async_business_domain_preference(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from compony_agents.subagents.spec import SubagentSpec

    settings = SimpleNamespace(
        agui_agent_domain="resume",
        agent_config_dir=tmp_path,
        litellm_master_key="test-key",
        openai_base_url="http://localhost/v1",
        openai_model="test-model",
        database_url="",
    )
    captured = _patch_supervisor(monkeypatch, settings)
    monkeypatch.setattr(
        main_agent,
        "enabled_businesses",
        lambda _settings: [
            _fake_business(
                "resume",
                subagents=[
                    SubagentSpec(
                        name="parse",
                        description="Parse a resume.",
                        mode="workflow",
                        background=True,
                        graph_id="resume.parse",
                    )
                ],
            )
        ],
    )

    main_agent.create_main_graph()

    assert "`resume` specialist as a starting point" not in captured["system_prompt"]
    assert "Ignoring AGUI_AGENT_DOMAIN='resume'" in caplog.text


def test_create_main_graph_enforces_unique_subagent_names(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = SimpleNamespace(
        agui_agent_domain="billing",
        agent_config_dir=tmp_path,
        litellm_master_key="test-key",
        openai_base_url="http://localhost/v1",
        openai_model="test-model",
        database_url="",
    )
    duplicate = {"name": "billing", "description": "collides with the domain agent"}
    _patch_supervisor(monkeypatch, settings)
    monkeypatch.setattr(
        main_agent, "create_domain_subagents", lambda **_: [{"name": "billing", "description": "x"}]
    )
    monkeypatch.setattr(
        main_agent, "enabled_businesses", lambda _settings: [_fake_business("billing")]
    )

    with pytest.raises(ValueError, match="unique"):
        main_agent.create_main_graph(additional_subagents=[duplicate])


def _two_business_settings(tmp_path, **overrides):  # pragma: no cover - test helper
    return SimpleNamespace(
        agent_config_dir=tmp_path,
        litellm_master_key="test-key",
        openai_base_url="http://localhost/v1",
        openai_model="test-model",
        database_url="",
        **overrides,
    )


def test_create_main_graph_routes_multi_business_without_a_favoured_domain(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AGUI_AGENT_DOMAIN unset must not silently pick one business out of several.

    The single-business default ("resume") made the supervisor biased toward a domain
    that later deployments may not even enable; with no preference the routing is left to
    each business's DESCRIPTION.
    """
    settings = _two_business_settings(tmp_path, agui_agent_domain="")
    captured = _patch_supervisor(monkeypatch, settings)
    monkeypatch.setattr(
        main_agent,
        "create_domain_subagents",
        lambda **kwargs: (
            captured.update(kwargs)
            or [
                {"name": "billing", "description": "Billing"},
                {"name": "shipping", "description": "Shipping"},
            ]
        ),
    )
    monkeypatch.setattr(
        main_agent,
        "enabled_businesses",
        lambda _settings: [_fake_business("billing"), _fake_business("shipping")],
    )

    main_agent.create_main_graph()

    assert "starting point" not in captured["system_prompt"]
    assert captured["enabled_domains"] == ["billing", "shipping"]
    # Both businesses still reach the supervisor as domain agents.
    assert [entry["name"] for entry in captured["subagents"]] == ["billing", "shipping"]


def test_create_main_graph_prefers_the_only_business_when_nothing_is_configured(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _two_business_settings(tmp_path, agui_agent_domain="")
    captured = _patch_supervisor(monkeypatch, settings)
    monkeypatch.setattr(
        main_agent, "create_domain_subagents", lambda **_: [{"name": "resume", "description": "x"}]
    )
    monkeypatch.setattr(
        main_agent, "enabled_businesses", lambda _settings: [_fake_business("resume")]
    )

    main_agent.create_main_graph()

    assert "`resume` specialist as a starting point" in captured["system_prompt"]


def test_create_main_graph_checks_declared_subagents_against_built_graphs(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A business that declares a graph it does not build must fail at assembly."""
    from compony_agents.subagents.spec import SubagentSpec

    settings = _two_business_settings(tmp_path, agui_agent_domain="billing")
    _patch_supervisor(monkeypatch, settings)
    monkeypatch.setattr(main_agent, "create_domain_subagents", lambda **_: [])
    declared = [SubagentSpec(name="intake", description="Runs intake.", mode="workflow")]
    monkeypatch.setattr(
        main_agent,
        "enabled_businesses",
        lambda _settings: [_fake_business("billing", subagents=declared, workflows=[])],
    )

    with pytest.raises(RuntimeError, match="declared but not provided: intake"):
        main_agent.create_main_graph()
