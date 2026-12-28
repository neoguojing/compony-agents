"""Business contract tests: Business constructs its parameters into subagent arrays."""

import pytest
from deepagents import CompiledSubAgent

from compony_agents.subagents.business import Business


def _business(subagents=(), async_subagents=(), **attrs: object) -> Business:
    base: dict[str, object] = {
        "name": "talent",
        "description": "Test business.",
        "subagents": subagents,
        "async_subagents": async_subagents,
    }
    base.update(attrs)
    return type("TestBusiness", (Business,), base)()


def test_business_create_subagents_can_override_with_compiled_subagent() -> None:
    custom_graph = object()

    class CustomBusiness(Business):
        name = "talent"
        description = "Custom."

        def create_subagents(self, model: object, *, checkpointer: object = None) -> list:
            return [
                CompiledSubAgent(
                    name="data-analyzer",
                    description="Specialized agent for complex data analysis tasks",
                    runnable=custom_graph,  # type: ignore[typeddict-item]
                )
            ]

    built = CustomBusiness().create_subagents(object())
    assert built == [
        {
            "name": "data-analyzer",
            "description": "Specialized agent for complex data analysis tasks",
            "runnable": custom_graph,
        }
    ]


def test_business_validate_rejects_mixed_sync_and_async_arrays() -> None:
    business = _business(
        subagents=(
            {
                "name": "sync",
                "description": "Sync.",
                "system_prompt": "Sync.",
            },
        ),
        async_subagents=(
            {
                "name": "async",
                "description": "Async.",
                "graph_id": "talent.async",
            },
        ),
    )
    with pytest.raises(ValueError, match="mixes synchronous and asynchronous"):
        business.validate()


def test_business_validate_rejects_duplicate_names_and_unnamespaced_graph_ids() -> None:
    duplicate = _business(
        subagents=(
            {"name": "a", "description": "one", "system_prompt": "x"},
            {"name": "a", "description": "two", "system_prompt": "x"},
        )
    )
    with pytest.raises(ValueError, match="duplicate subagent names"):
        duplicate.validate()

    unnamespaced = _business(
        async_subagents=(
            {
                "name": "a",
                "description": "one",
                "graph_id": "parse",
            },
        )
    )
    with pytest.raises(ValueError, match="must be namespaced"):
        unnamespaced.validate()


def test_native_subagent_fields_pass_through_unchanged() -> None:
    tool = object()
    middleware = object()
    interrupt_on = {"dangerous_tool": True}
    response_format = {"type": "object"}
    permissions = [object()]
    sync_subagent = {
        "name": "research-agent",
        "description": "Used to research more in depth questions",
        "system_prompt": "You are a great researcher",
        "mode": "fork",
        "tools": [tool],
        "model": "openai:gpt-6.1-sol",
        "middleware": [middleware],
        "interrupt_on": interrupt_on,
        "skills": ["/skills/researcher/"],
        "response_format": response_format,
        "permissions": permissions,
    }
    compiled_runnable = object()
    compiled_subagent = CompiledSubAgent(
        name="data-analyzer",
        description="Specialized agent for complex data analysis tasks",
        runnable=compiled_runnable,  # type: ignore[typeddict-item]
        mode="fork",
    )
    business = _business(subagents=(sync_subagent, compiled_subagent))

    assert business.create_subagents(object()) == [sync_subagent, compiled_subagent]


def test_native_async_subagent_fields_pass_through_unchanged() -> None:
    subagent = {
        "name": "coder",
        "description": "Coding agent for code generation and review",
        "graph_id": "talent.coder",
        "url": "https://coder-deployment.langsmith.dev",
        "headers": {"X-API-Key": "secret"},
        "mode": "fork",
        "update_strategy": "enqueue",
        "webhook": "https://hooks.test/done",
        "notify_parent": False,
    }
    business = _business(async_subagents=(subagent,))

    specs = business.create_async_subagents()

    assert specs == [subagent]


def test_business_attributes_build_a_sync_subagent() -> None:
    def internet_search(query: str) -> list[str]:
        return [query]

    class ResearcherBusiness(Business):
        name = "researcher"
        description = "Research business."
        system_prompt = "You are a great researcher"
        tools = [internet_search]
        model = "openai:gpt-6.1-sol"
        skills = ["/skills/researcher/"]

    assert ResearcherBusiness().create_subagents(object()) == [  # type: ignore[arg-type]
        {
            "name": "researcher",
            "description": "Research business.",
            "system_prompt": "You are a great researcher",
            "mode": "isolated",
            "tools": [internet_search],
            "model": "openai:gpt-6.1-sol",
            "skills": ["/skills/researcher/"],
        }
    ]


def test_business_attributes_build_compiled_and_async_subagents() -> None:
    custom_graph = object()

    class AnalyzerBusiness(Business):
        name = "analyzer"
        description = "Data analysis business."
        runnable = custom_graph  # type: ignore[assignment]
        mode = "fork"

    assert AnalyzerBusiness().create_subagents(object()) == [  # type: ignore[arg-type]
        {
            "name": "analyzer",
            "description": "Data analysis business.",
            "runnable": custom_graph,
            "mode": "fork",
        }
    ]

    class CoderBusiness(Business):
        name = "coder"
        description = "Coding business."
        graph_id = "coder.coder"
        url = "https://coder-deployment.langsmith.dev"
        headers = {"X-API-Key": "secret"}
        update_strategy = "enqueue"
        webhook = "https://hooks.test/done"
        notify_parent = False
        mode = "fork"

    assert CoderBusiness().create_async_subagents() == [
        {
            "name": "coder",
            "description": "Coding business.",
            "graph_id": "coder.coder",
            "url": "https://coder-deployment.langsmith.dev",
            "headers": {"X-API-Key": "secret"},
            "mode": "fork",
            "update_strategy": "enqueue",
            "webhook": "https://hooks.test/done",
            "notify_parent": False,
        }
    ]


def test_business_subclass_combines_multiple_subagents_from_attributes() -> None:
    class MultiBusiness(Business):
        name = "multi"
        description = "Multi-subagent business."
        system_prompt = "Default researcher prompt"
        model = "openai:gpt-6.1-sol"

        def create_subagents(self, model: object, *, checkpointer: object = None) -> list:
            return [
                self.subagent(name="researcher", description="Research."),
                self.subagent(
                    name="reviewer",
                    description="Reviews.",
                    system_prompt="You are a reviewer",
                    skills=["/skills/reviewer/"],
                ),
            ]

    built = MultiBusiness().create_subagents(object())
    assert [entry["name"] for entry in built] == ["researcher", "reviewer"]
    assert built[0]["system_prompt"] == "Default researcher prompt"
    assert built[1]["system_prompt"] == "You are a reviewer"
    assert built[1]["skills"] == ["/skills/reviewer/"]


def test_resume_sync_business_example_builds_compiled_parser_subagent() -> None:
    from compony_agents.subagents.resume.business import ResumeSyncBusiness

    class Model:
        def with_structured_output(self, _schema: object) -> object:
            return object()

    business = ResumeSyncBusiness()
    business.validate()
    assert business.is_async is False

    built = business.create_subagents(Model())  # type: ignore[arg-type]

    assert [entry["name"] for entry in built] == ["resume_parser"]
    assert "runnable" in built[0]
    assert "resume PDF" in built[0]["description"]


def test_resume_async_business_example_declares_native_async_subagent() -> None:
    from compony_agents.subagents.resume.business import (
        ResumeAsyncBusiness,
        ResumeBusiness,
    )

    assert ResumeBusiness is ResumeAsyncBusiness
    business = ResumeAsyncBusiness()
    business.validate()
    assert business.is_async is True
    assert business.create_subagents(object()) == []  # type: ignore[arg-type]

    specs = business.create_async_subagents()
    assert [spec["name"] for spec in specs] == ["resume-async-pdf-parse"]
    assert [spec["graph_id"] for spec in specs] == ["resume.pdf_parse"]
    assert specs == list(business.async_subagents)
