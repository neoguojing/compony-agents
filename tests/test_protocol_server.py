import asyncio
import time
from contextlib import contextmanager
from typing import Any

import pytest
from fastapi.testclient import TestClient

from compony_agents.protocol_server.server import create_app, extract_user_payload


class InMemoryStore:
    """ProtocolStore stand-in with the same async surface."""

    def __init__(self) -> None:
        self.threads: dict[str, dict[str, Any]] = {}
        self.runs: dict[str, dict[str, Any]] = {}

    async def setup(self) -> None:
        return None

    async def create_thread(self, thread_id: str) -> dict[str, Any]:
        thread = {"thread_id": thread_id, "created_at": "now", "messages": [], "values": {}}
        self.threads[thread_id] = thread
        return thread

    async def get_thread(self, thread_id: str) -> dict[str, Any] | None:
        return self.threads.get(thread_id)

    async def append_thread_message(self, thread_id: str, role: str, content: str) -> None:
        if thread := self.threads.get(thread_id):
            thread["messages"].append({"role": role, "content": content})

    async def set_thread_result(self, thread_id: str, messages: list[dict[str, Any]]) -> None:
        if thread := self.threads.get(thread_id):
            thread["messages"] = list(messages)
            thread["values"] = {"messages": list(messages)}

    async def create_run(self, run_id: str, thread_id: str, assistant_id: str) -> dict[str, Any]:
        run = {
            "run_id": run_id,
            "thread_id": thread_id,
            "assistant_id": assistant_id,
            "status": "pending",
            "created_at": "now",
            "error": None,
        }
        self.runs[run_id] = run
        return run

    async def get_run(self, run_id: str) -> dict[str, Any] | None:
        return self.runs.get(run_id)

    async def list_active_runs(self, thread_id: str) -> list[dict[str, Any]]:
        return [r for r in self.runs.values() if r["thread_id"] == thread_id]

    async def update_run(
        self, run_id: str, status: str, error: str | None = None
    ) -> dict[str, Any] | None:
        run = self.runs.get(run_id)
        if run is None:
            return None
        run["status"] = status
        run["error"] = error
        return run

    async def cancel_active_runs(self, thread_id: str) -> list[str]:
        cancelled = [
            r["run_id"]
            for r in self.runs.values()
            if r["thread_id"] == thread_id and r["status"] in ("pending", "running")
        ]
        for run_id in cancelled:
            self.runs[run_id]["status"] = "cancelled"
        return cancelled


def _wait_for_status(client: TestClient, thread_id: str, run_id: str, wanted: str) -> dict:
    deadline = time.time() + 10
    while time.time() < deadline:
        run = client.get(f"/threads/{thread_id}/runs/{run_id}").json()
        if run["status"] == wanted:
            return run
        time.sleep(0.05)
    raise AssertionError(f"run {run_id} never reached {wanted}")


@contextmanager
def _client(store: InMemoryStore, registry: dict[str, Any], api_key: str = ""):
    # Context manager keeps ONE portal/event loop across requests, so fire-and-forget
    # run tasks survive past the response that created them (and lifespan runs setup()).
    with TestClient(create_app(store, registry, api_key=api_key)) as client:  # type: ignore[arg-type]
        yield client


async def _echo(payload: dict[str, Any], thread_id: str) -> dict[str, Any]:
    return {"echo": payload, "thread_id": thread_id}


async def _boom(payload: dict[str, Any], thread_id: str) -> dict[str, Any]:
    raise RuntimeError("graph exploded")


async def _hang(payload: dict[str, Any], thread_id: str) -> dict[str, Any]:
    await asyncio.sleep(30)
    return {"done": True}


def test_run_lifecycle_success() -> None:
    store = InMemoryStore()
    with _client(store, {"resume.pdf_parse": _echo}) as client:
        thread_id = client.post("/threads").json()["thread_id"]
        run = client.post(
            f"/threads/{thread_id}/runs",
            json={
                "assistant_id": "resume.pdf_parse",
                "input": {"messages": [{"role": "user", "content": "/data/cv.pdf"}]},
            },
        ).json()
        assert run["status"] == "pending"

        finished = _wait_for_status(client, thread_id, run["run_id"], "success")
        assert finished["error"] is None
        thread = client.get(f"/threads/{thread_id}").json()
        values = thread["values"]["messages"]
        assert values[-1]["role"] == "assistant"
        assert "/data/cv.pdf" in values[-1]["content"]


def test_json_message_routes_payload() -> None:
    store = InMemoryStore()
    with _client(store, {"custom.workflow": _echo}) as client:
        thread_id = client.post("/threads").json()["thread_id"]
        run = client.post(
            f"/threads/{thread_id}/runs",
            json={
                "assistant_id": "custom.workflow",
                "input": {"messages": [{"role": "user", "content": '{"file_paths": ["/a.pdf"]}'}]},
            },
        ).json()
        _wait_for_status(client, thread_id, run["run_id"], "success")
        thread = client.get(f"/threads/{thread_id}").json()
        assert '"/a.pdf"' in thread["values"]["messages"][-1]["content"]


def test_handler_failure_recorded_as_error() -> None:
    store = InMemoryStore()
    with _client(store, {"bad": _boom}) as client:
        thread_id = client.post("/threads").json()["thread_id"]
        run = client.post(
            f"/threads/{thread_id}/runs",
            json={"assistant_id": "bad", "input": {"messages": [{"role": "user", "content": "x"}]}},
        ).json()
        finished = _wait_for_status(client, thread_id, run["run_id"], "error")
        assert "RuntimeError: graph exploded" in finished["error"]


def test_unknown_assistant_rejected() -> None:
    with _client(InMemoryStore(), {"known": _echo}) as client:
        thread_id = client.post("/threads").json()["thread_id"]
        response = client.post(
            f"/threads/{thread_id}/runs",
            json={"assistant_id": "ghost", "input": {"messages": []}},
        )
        assert response.status_code == 404
        assert "known" in response.json()["detail"]


def test_cancel_marks_and_interrupts() -> None:
    store = InMemoryStore()
    with _client(store, {"slow": _hang}) as client:
        thread_id = client.post("/threads").json()["thread_id"]
        run = client.post(
            f"/threads/{thread_id}/runs",
            json={
                "assistant_id": "slow",
                "input": {"messages": [{"role": "user", "content": "go"}]},
            },
        ).json()
        _wait_for_status(client, thread_id, run["run_id"], "running")
        cancelled = client.post(f"/threads/{thread_id}/runs/{run['run_id']}/cancel").json()
        assert cancelled["status"] == "cancelled"


def test_api_key_required_when_configured() -> None:
    with _client(InMemoryStore(), {"x": _echo}, api_key="secret") as client:
        assert client.post("/threads").status_code == 401
        client.headers["Authorization"] = "Bearer secret"
        assert client.post("/threads").status_code == 200
        assert client.get("/ok").status_code == 200  # health stays open


def test_extract_user_payload_shapes() -> None:
    text, payload = extract_user_payload(
        {"input": {"messages": [{"role": "user", "content": "/a.pdf"}]}}
    )
    assert (text, payload) == ("/a.pdf", {"file_path": "/a.pdf"})
    _text, payload = extract_user_payload(
        {"input": {"messages": [{"role": "user", "content": '{"file_paths": ["a"]}'}]}}
    )
    assert payload == {"file_paths": ["a"]}
    _text, parts = extract_user_payload(
        {
            "input": {
                "messages": [{"role": "user", "content": [{"type": "text", "text": "/data/x.pdf"}]}]
            }
        }
    )
    assert parts == {"file_path": "/data/x.pdf"}


def _stub_business(
    name: str,
    *,
    subagents: tuple = (),
    handlers: dict[str, Any] | None = None,
):
    from compony_agents.subagents.business import Business

    class StubBusiness(Business):
        pass

    StubBusiness.name = name
    StubBusiness.description = f"{name} business."
    StubBusiness.subagents = subagents
    StubBusiness.task_handlers = lambda self, model, checkpointer: dict(handlers or {})
    return StubBusiness()


def test_handler_registry_merges_several_businesses() -> None:
    """One carrier instance hosting many businesses (multi-tenant deployment)."""
    from compony_agents.protocol_server.server import build_handler_registry
    from compony_agents.subagents.spec import SubagentSpec

    def business(name: str, graph: str):
        return _stub_business(
            name,
            subagents=(
                SubagentSpec(
                    name=graph,
                    description=f"{name} {graph}.",
                    background=True,
                ),
            ),
            handlers={f"{name}.{graph}": lambda *a: None},
        )

    registry = build_handler_registry(
        [business("resume", "parse"), business("talent", "parse")],
        lambda item: item.task_handlers(None, None),
    )

    # Namespaced ids keep the two same-named workflows apart in one registry.
    assert sorted(registry) == ["resume.parse", "talent.parse"]


def test_handler_registry_rejects_an_unnamespaced_collision() -> None:
    from compony_agents.protocol_server.server import build_handler_registry

    legacy = [
        _stub_business("resume", handlers={"parse": lambda *a: None}),
        _stub_business("talent", handlers={"parse": lambda *a: None}),
    ]

    # Businesses predating the spec layer can still collide; that must be a startup
    # error, not one business silently shadowing another's runs.
    with pytest.raises(RuntimeError, match="claimed by two hosted businesses"):
        build_handler_registry(legacy, lambda item: item.task_handlers(None, None))


def test_handler_registry_requires_declared_backgrounds_to_be_hosted() -> None:
    from compony_agents.protocol_server.server import build_handler_registry
    from compony_agents.subagents.spec import SubagentSpec

    business = _stub_business(
        "talent",
        subagents=(SubagentSpec(name="scan", description="Scans.", background=True),),
    )

    with pytest.raises(RuntimeError, match="declared but not provided: talent.scan"):
        build_handler_registry([business], lambda item: item.task_handlers(None, None))


def test_handler_registry_rejects_synchronous_businesses() -> None:
    from compony_agents.protocol_server.server import build_handler_registry
    from compony_agents.subagents.spec import SubagentSpec

    business = _stub_business(
        "talent",
        subagents=(SubagentSpec(name="scan", description="Scans.", mode="workflow"),),
    )

    with pytest.raises(RuntimeError, match="cannot host synchronous business"):
        build_handler_registry([business], lambda item: item.task_handlers(None, None))
