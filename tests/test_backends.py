"""Async carrier backends: a business needs background execution, not a protocol server.

``protocol_server`` is one implementation behind ``subagents.backends``. The test that
matters for a multi-business platform is that swapping the carrier is a declaration
change, not a code change.
"""

from types import SimpleNamespace
from typing import Any

import pytest

from compony_agents.subagents import backends, spec
from compony_agents.subagents.business import Business
from compony_agents.subagents.resume.business import ResumeBusiness
from compony_agents.subagents.spec import SubagentSpec


def _business(
    name: str = "talent",
    *,
    subagents: tuple[SubagentSpec, ...] = (),
    async_backend: str | None = None,
) -> Business:
    attrs: dict[str, Any] = {
        "name": name,
        "description": f"{name} business.",
        "subagents": subagents,
    }
    if async_backend is not None:
        attrs["async_backend"] = async_backend
    return type("TestBusiness", (Business,), attrs)()


def test_default_carrier_builds_a_native_async_subagent_spec(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in ("RESUME_PROTOCOL_URL", "PROTOCOL_SHARED_URL"):
        monkeypatch.delenv(var, raising=False)

    specs = backends.build_async_subagents(
        ResumeBusiness(),
        SimpleNamespace(agent_protocol_url="http://agent-server:2024", protocol_api_key="k"),
    )

    assert {entry["graph_id"] for entry in specs} == {"resume.pdf_parse"}
    assert specs[0]["url"] == "http://agent-server:2024"
    assert specs[0]["headers"] == {"Authorization": "Bearer k"}
    # Nothing platform-invented leaks into the spec the supervisor hands deepagents.
    assert set(specs[0]) <= {"name", "description", "graph_id", "url", "headers"}


def test_native_carrier_fields_are_forwarded_untouched() -> None:
    business = _business(
        subagents=(
            SubagentSpec(
                name="long",
                description="Long job.",
                background=True,
                launch_mode="fork",
                update_strategy="enqueue",
                webhook="https://hooks.test/done",
                notify_parent=False,
            ),
        )
    )

    entry = backends.build_async_subagents(
        business, SimpleNamespace(agent_protocol_url="http://x:2024", protocol_api_key="")
    )[0]

    assert entry["mode"] == "fork"
    assert entry["update_strategy"] == "enqueue"
    assert entry["webhook"] == "https://hooks.test/done"
    assert entry["notify_parent"] is False
    assert "headers" not in entry


def test_missing_endpoint_keeps_the_asgi_semantics_of_the_native_spec() -> None:
    specs = backends.build_async_subagents(
        ResumeBusiness(), SimpleNamespace(agent_protocol_url="", protocol_api_key="")
    )

    assert all("url" not in entry for entry in specs)


def test_a_second_carrier_is_just_a_registration(monkeypatch: pytest.MonkeyPatch) -> None:
    """No business or assembly code changes when the carrier does."""

    class InProcessBackend:
        name = "in_process"

        def resolve(self, business_id: str, assistant: dict, settings: object) -> dict:
            return {"name": assistant["name"], "graph_id": assistant["graph_id"], "local": True}

    monkeypatch.setitem(backends.BACKENDS, "in_process", InProcessBackend())
    # async_backend switches the whole business; spec backend= switches one entry.
    business = _business(
        async_backend="in_process",
        subagents=(
            SubagentSpec(name="a", description="d", background=True, backend="in_process"),
            SubagentSpec(name="b", description="d", background=True),
        ),
    )

    specs = backends.build_async_subagents(business, SimpleNamespace())

    assert [entry["local"] for entry in specs] == [True, True]
    assert all("url" not in entry for entry in specs)


def test_per_assistant_backend_overrides_the_business_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    served: list[str] = []

    class Recorder:
        name = "recorder"

        def resolve(self, business_id: str, assistant: dict, settings: object) -> dict | None:
            served.append(assistant["graph_id"])
            return None  # carrier declines: the assistant must not reach the supervisor

    monkeypatch.setitem(backends.BACKENDS, "recorder", Recorder())
    business = _business(
        subagents=(
            SubagentSpec(name="a", description="d", background=True, backend="recorder"),
            SubagentSpec(name="b", description="d", background=True),
        )
    )

    specs = backends.build_async_subagents(business, SimpleNamespace(agent_protocol_url="http://x"))

    assert served == ["talent.a"]
    assert [entry["graph_id"] for entry in specs] == ["talent.b"]


def test_unknown_carrier_name_fails_loudly_with_the_registry() -> None:
    business = _business(
        subagents=(SubagentSpec(name="a", description="d", background=True, backend="telepathy"),)
    )

    with pytest.raises(LookupError, match="Unknown async backend 'telepathy'"):
        backends.build_async_subagents(business, SimpleNamespace())

    assert backends.DEFAULT_BACKEND in backends.BACKENDS


def test_hosted_graph_ids_match_the_subagent_declaration() -> None:
    resume = ResumeBusiness()
    declared = spec.background_graph_ids("resume", resume.subagent_specs)

    assert backends.hosted_graph_ids(resume) == declared
