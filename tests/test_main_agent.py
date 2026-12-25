from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain.agents.middleware import ToolCallLimitMiddleware
from langchain_core.runnables import RunnableLambda

from compony_agents.agents import main_agent, runtime
from compony_agents.domains import registry as domain_registry
from compony_agents.platform.registry import ModuleManifest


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
    )
    domain_subagents = [{"name": "billing", "description": "Billing specialist"}]
    captured: dict[str, object] = {}
    main_tools = [object()]
    billing_tools = [object()]
    monkeypatch.setattr(main_agent, "get_settings", lambda: settings)
    monkeypatch.setattr(main_agent, "load_agent", lambda *_: None)
    monkeypatch.setattr(main_agent, "create_domain_subagents", lambda **_: domain_subagents)
    monkeypatch.setattr(main_agent, "ChatOpenAI", lambda **_: "model")
    monkeypatch.setattr(
        main_agent,
        "create_deep_agent",
        lambda **kwargs: captured.update(kwargs) or "compiled-main-graph",
    )

    graph = main_agent.create_main_graph(
        domain_tools={"billing": billing_tools},
        tools=main_tools,
    )

    assert graph == "compiled-main-graph"
    assert captured["name"] == "main_agent"
    assert captured["tools"] == main_tools
    assert captured["subagents"] == domain_subagents
    limits = captured["middleware"]
    assert all(isinstance(m, ToolCallLimitMiddleware) for m in limits)
    assert len(limits) == 3  # global cap + submit_background_task + task
    assert "general-purpose main agent and supervisor" in captured["system_prompt"]
    assert "`billing` specialist as a starting point" in captured["system_prompt"]


def test_create_main_graph_registers_additional_subagents(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = SimpleNamespace(
        agui_agent_domain="billing",
        agent_config_dir=tmp_path,
        litellm_master_key="test-key",
        openai_base_url="http://localhost/v1",
        openai_model="test-model",
    )
    compiled_subagent = {
        "name": "pdf_parser",
        "description": "Parse PDFs",
        "runnable": RunnableLambda(lambda state: state),
    }
    captured: dict[str, object] = {}
    monkeypatch.setattr(main_agent, "get_settings", lambda: settings)
    monkeypatch.setattr(main_agent, "load_agent", lambda *_: None)
    monkeypatch.setattr(main_agent, "create_domain_subagents", lambda **_: [])
    monkeypatch.setattr(main_agent, "ChatOpenAI", lambda **_: "model")
    monkeypatch.setattr(
        main_agent,
        "create_deep_agent",
        lambda **kwargs: captured.update(kwargs) or "compiled-main-graph",
    )

    graph = main_agent.create_main_graph(additional_subagents=[compiled_subagent])

    assert graph == "compiled-main-graph"
    assert captured["subagents"] == [compiled_subagent]


def test_create_main_graph_falls_back_to_an_enabled_domain(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = SimpleNamespace(
        agui_agent_domain="other_domain",
        agent_config_dir=tmp_path,
        litellm_master_key="test-key",
        openai_base_url="http://localhost/v1",
        openai_model="test-model",
        database_url="",
    )
    module = ModuleManifest(
        id="resume",
        version="1.0",
        description="Resume specialist",
        agent_domain="resume",
        memory_enabled=False,
    )
    captured: dict[str, object] = {}
    monkeypatch.setattr(main_agent, "get_settings", lambda: settings)
    monkeypatch.setattr(main_agent, "_configured_modules", lambda _settings: [module])
    monkeypatch.setattr(main_agent, "load_agent", lambda *_: None)
    monkeypatch.setattr(
        main_agent,
        "create_domain_subagents",
        lambda **kwargs: captured.update(kwargs) or [],
    )
    monkeypatch.setattr(main_agent, "ChatOpenAI", lambda **_: "model")
    monkeypatch.setattr(
        main_agent,
        "create_deep_agent",
        lambda **kwargs: captured.update(kwargs) or "compiled-main-graph",
    )

    graph = main_agent.create_main_graph()

    assert graph == "compiled-main-graph"
    assert captured["enabled_domains"] == ["resume"]
    assert "`resume` specialist as a starting point" in captured["system_prompt"]


def test_create_main_graph_registers_resume_workflows_under_resume_domain(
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
        resume_file_dir=None,
    )
    module = ModuleManifest(
        id="resume",
        version="1.0",
        description="Resume specialist",
        agent_domain="resume",
        workflows=["resume.pdf_parse", "resume.batch_parse"],
    )
    resume_workflows = [
        {"name": "resume_parser", "description": "Parse one resume"},
        {"name": "resume_batch_parser", "description": "Parse multiple resumes"},
    ]
    resume_domain = {"name": "resume", "description": "Resume domain"}
    captured: dict[str, object] = {}
    monkeypatch.setattr(main_agent, "get_settings", lambda: settings)
    monkeypatch.setattr(main_agent, "_configured_modules", lambda _settings: [module])
    monkeypatch.setattr(main_agent, "load_agent", lambda *_: None)
    monkeypatch.setattr(main_agent, "ChatOpenAI", lambda **_: "model")
    monkeypatch.setattr(
        main_agent,
        "create_module_workflow_subagents",
        lambda _module_id, _workflow_ids, **_: resume_workflows,
    )
    monkeypatch.setattr(
        main_agent,
        "create_domain_subagents",
        lambda **kwargs: captured.update(kwargs) or [resume_domain],
    )
    monkeypatch.setattr(
        main_agent,
        "create_deep_agent",
        lambda **kwargs: captured.update(kwargs) or "compiled-main-graph",
    )

    graph = main_agent.create_main_graph()

    assert graph == "compiled-main-graph"
    assert captured["subagents_by_domain"] == {"resume": resume_workflows}
    assert captured["subagents"] == [resume_domain]


def test_domain_workflow_registry_selects_configured_subagents(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parser = {"name": "resume_parser", "description": "Parse one resume"}
    batch_parser = {"name": "resume_batch_parser", "description": "Parse multiple resumes"}
    monkeypatch.setattr(
        domain_registry,
        "DOMAIN_WORKFLOW_SUBAGENT_FACTORIES",
        {"resume": lambda **_: [parser, batch_parser]},
    )

    selected = domain_registry.create_module_workflow_subagents(
        "resume",
        ["resume.batch_parse"],
        model=object(),  # type: ignore[arg-type]
    )

    assert selected == [batch_parser]

    with pytest.raises(LookupError, match="No workflow subagent factory"):
        domain_registry.create_module_workflow_subagents(
            "unknown",
            ["unknown.parse"],
            model=object(),  # type: ignore[arg-type]
        )
