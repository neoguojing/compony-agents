"""Async carrier backends: a business needs background execution, not a protocol server.

``protocol_server`` is one implementation behind ``subagents.backends``. The test that
matters for a multi-business platform is that swapping the carrier is a declaration
change, not a code change.
"""

from types import SimpleNamespace

import pytest

from compony_agents.subagents import backends, spec
from compony_agents.subagents.resume import business as resume_business


def test_default_carrier_builds_a_native_async_subagent_spec(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in ("RESUME_PROTOCOL_URL", "PROTOCOL_SHARED_URL"):
        monkeypatch.delenv(var, raising=False)

    specs = backends.build_async_subagents(
        resume_business,
        SimpleNamespace(agent_protocol_url="http://agent-server:2024", protocol_api_key="k"),
    )

    assert {entry["graph_id"] for entry in specs} == {
        "resume.pdf_parse",
        "resume.batch_parse",
    }
    assert specs[0]["url"] == "http://agent-server:2024"
    assert specs[0]["headers"] == {"Authorization": "Bearer k"}
    # Nothing platform-invented leaks into the spec the supervisor hands deepagents.
    assert set(specs[0]) <= {"name", "description", "graph_id", "url", "headers"}


def test_native_carrier_fields_are_forwarded_untouched() -> None:
    module = SimpleNamespace(
        NAME="talent",
        ASYNC_ASSISTANTS=[
            {
                "name": "talent-async-long",
                "description": "Long job",
                "graph_id": "talent.long",
                "backend": "agent_protocol",
                "mode": "fork",
                "update_strategy": "enqueue",
                "webhook": "https://hooks.test/done",
                "notify_parent": False,
            }
        ],
    )

    entry = backends.build_async_subagents(
        module, SimpleNamespace(agent_protocol_url="http://x:2024", protocol_api_key="")
    )[0]

    assert entry["mode"] == "fork"
    assert entry["update_strategy"] == "enqueue"
    assert entry["webhook"] == "https://hooks.test/done"
    assert entry["notify_parent"] is False
    assert "headers" not in entry


def test_missing_endpoint_keeps_the_asgi_semantics_of_the_native_spec() -> None:
    specs = backends.build_async_subagents(
        resume_business, SimpleNamespace(agent_protocol_url="", protocol_api_key="")
    )

    assert all("url" not in entry for entry in specs)


def test_a_second_carrier_is_just_a_registration(monkeypatch: pytest.MonkeyPatch) -> None:
    """No business or assembly code changes when the carrier does."""

    class InProcessBackend:
        name = "in_process"

        def resolve(self, business_id: str, assistant: dict, settings: object) -> dict:
            return {"name": assistant["name"], "graph_id": assistant["graph_id"], "local": True}

    monkeypatch.setitem(backends.BACKENDS, "in_process", InProcessBackend())
    # ASYNC_BACKEND switches the whole business; assistant["backend"] switches one entry.
    module = SimpleNamespace(
        NAME="talent",
        ASYNC_BACKEND="in_process",
        ASYNC_ASSISTANTS=[
            {"name": "a", "description": "d", "graph_id": "talent.a", "backend": "in_process"},
            {"name": "b", "description": "d", "graph_id": "talent.b"},
        ],
    )

    specs = backends.build_async_subagents(module, SimpleNamespace())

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
    module = SimpleNamespace(
        NAME="talent",
        ASYNC_ASSISTANTS=[
            {"name": "a", "description": "d", "graph_id": "talent.a", "backend": "recorder"},
            {"name": "b", "description": "d", "graph_id": "talent.b"},
        ],
    )

    specs = backends.build_async_subagents(module, SimpleNamespace(agent_protocol_url="http://x"))

    assert served == ["talent.a"]
    assert [entry["graph_id"] for entry in specs] == ["talent.b"]


def test_unknown_carrier_name_fails_loudly_with_the_registry() -> None:
    module = SimpleNamespace(
        NAME="talent",
        ASYNC_ASSISTANTS=[
            {"name": "a", "description": "d", "graph_id": "talent.a", "backend": "telepathy"}
        ],
    )

    with pytest.raises(LookupError, match="Unknown async backend 'telepathy'"):
        backends.build_async_subagents(module, SimpleNamespace())

    assert backends.DEFAULT_BACKEND in backends.BACKENDS


def test_hosted_graph_ids_match_the_subagent_declaration() -> None:
    declared = spec.background_graph_ids("resume", spec.specs_of(resume_business))

    assert backends.hosted_graph_ids(resume_business) == declared
