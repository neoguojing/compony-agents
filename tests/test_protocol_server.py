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
def _client(store: InMemoryStore, assistant_id: str, handler: Any, api_key: str = ""):
    # Context manager keeps ONE portal/event loop across requests, so fire-and-forget
    # run tasks survive past the response that created them (and lifespan runs setup()).
    with TestClient(
        create_app(store, assistant_id, handler, api_key=api_key)  # type: ignore[arg-type]
    ) as client:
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
    with _client(store, "resume.pdf_parse", _echo) as client:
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
    with _client(store, "custom.workflow", _echo) as client:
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
    with _client(store, "bad", _boom) as client:
        thread_id = client.post("/threads").json()["thread_id"]
        run = client.post(
            f"/threads/{thread_id}/runs",
            json={"assistant_id": "bad", "input": {"messages": [{"role": "user", "content": "x"}]}},
        ).json()
        finished = _wait_for_status(client, thread_id, run["run_id"], "error")
        assert "RuntimeError: graph exploded" in finished["error"]


def test_unknown_assistant_rejected_without_mutating_thread() -> None:
    store = InMemoryStore()
    with _client(store, "known", _echo) as client:
        thread_id = client.post("/threads").json()["thread_id"]
        response = client.post(
            f"/threads/{thread_id}/runs",
            json={
                "assistant_id": "ghost",
                "input": {"messages": [{"role": "user", "content": "/data/cv.pdf"}]},
            },
        )
        assert response.status_code == 404
        assert "known" in response.json()["detail"]
        thread = client.get(f"/threads/{thread_id}").json()
        assert thread["messages"] == []
        assert store.runs == {}


def test_cancel_marks_and_interrupts() -> None:
    store = InMemoryStore()
    with _client(store, "slow", _hang) as client:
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


def test_cancel_terminal_run_is_a_noop() -> None:
    store = InMemoryStore()
    with _client(store, "resume.pdf_parse", _echo) as client:
        thread_id = client.post("/threads").json()["thread_id"]
        run = client.post(
            f"/threads/{thread_id}/runs",
            json={
                "assistant_id": "resume.pdf_parse",
                "input": {"messages": [{"role": "user", "content": "go"}]},
            },
        ).json()
        _wait_for_status(client, thread_id, run["run_id"], "success")
        cancelled = client.post(f"/threads/{thread_id}/runs/{run['run_id']}/cancel").json()
        assert cancelled["status"] == "success"


def test_api_key_required_when_configured() -> None:
    with _client(InMemoryStore(), "x", _echo, api_key="secret") as client:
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


def test_registered_servers_cover_declared_async_subagents() -> None:
    from compony_agents.protocol_server.servers import SERVERS, get_server
    from compony_agents.subagents.resume.business import ResumeBusiness

    declared = {entry["graph_id"] for entry in ResumeBusiness().async_subagents}
    assert declared <= set(SERVERS)
    server = get_server("resume.pdf_parse")
    assert server.graph_id == "resume.pdf_parse"
    assert callable(server.build_handler)


def test_unknown_protocol_server_graph_id_is_rejected() -> None:
    from compony_agents.protocol_server.servers import get_server

    with pytest.raises(LookupError, match="Unknown protocol server graph_id"):
        get_server("ghost.graph")


def test_resume_pdf_parse_server_builds_graph_and_runs_handler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    import compony_agents.protocol_server.servers.resume_pdf_parse as server_module
    from compony_agents.protocol_server.servers import get_server
    from compony_agents.protocol_server.servers.resume_pdf_parse import ResumePdfParseServer

    calls: dict[str, Any] = {}

    class FakeGraph:
        async def ainvoke(self, state: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
            calls["invoke"] = (state, config)
            return {"stored": True}

    def fake_create_graph(**kwargs: Any) -> FakeGraph:
        calls["graph_kwargs"] = kwargs
        return FakeGraph()

    class FakeBusinessConfig:
        def get_path(self, key: str) -> Any:
            return f"/var/lib/{key}"

    monkeypatch.setattr(server_module, "create_resume_parser_graph", fake_create_graph)
    settings = SimpleNamespace(business=lambda _biz: FakeBusinessConfig())
    server = get_server("resume.pdf_parse")
    assert isinstance(server.create_handler.__self__, ResumePdfParseServer)

    model = object()
    handler = server.build_handler(model, None, settings)  # type: ignore[arg-type]

    result = asyncio.run(handler({"file_path": "/resumes/cv.pdf"}, "thread-1"))

    assert result == {"stored": True}
    assert calls["graph_kwargs"] == {
        "model": model,
        "checkpointer": None,
        "allowed_file_root": "/var/lib/file_dir",
    }
    assert calls["invoke"] == (
        {"file_path": "/resumes/cv.pdf"},
        {"configurable": {"thread_id": "thread-1"}},
    )

    with pytest.raises(ValueError, match="requires a file_path"):
        asyncio.run(handler({}, "thread-2"))
