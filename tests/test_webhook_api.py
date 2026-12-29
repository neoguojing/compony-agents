from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from compony_agents import api


class _FakeGraph:
    def __init__(self, *, reply: str = "已收到后台任务结果", error: Exception | None = None):
        self.calls: list[tuple[Any, Any]] = []
        self.reply = reply
        self.error = error

    async def ainvoke(self, input: Any, config: Any = None) -> Any:
        self.calls.append((input, config))
        if self.error is not None:
            raise self.error
        return {"messages": [AIMessage(content=self.reply)]}


@pytest.fixture
def fake_graph(monkeypatch: pytest.MonkeyPatch) -> _FakeGraph:
    graph = _FakeGraph()
    settings = api.Settings(
        _env_file=None,
        protocol_api_key="",
        agent_recursion_limit=42,
    )
    monkeypatch.setattr(api, "get_settings", lambda: settings)
    monkeypatch.setattr(api, "get_main_graph", lambda: graph)
    return graph


def test_webhook_invokes_main_graph_on_parent_thread(fake_graph: _FakeGraph) -> None:
    client = TestClient(api.app)

    response = client.post(
        "/api/webhooks/agent-run",
        json={
            "event": "agent.run.finished",
            "run_id": "run-1",
            "thread_id": "resume-thread-1",
            "assistant_id": "resume.pdf_parse",
            "status": "success",
            "result": {"status": "saved", "document_id": "doc-1"},
            "error": None,
            "parent_thread_id": "main-thread-1",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload == {
        "status": "processed",
        "thread_id": "main-thread-1",
        "run_id": "run-1",
        "assistant_id": "resume.pdf_parse",
        "reply": "已收到后台任务结果",
    }
    assert len(fake_graph.calls) == 1
    graph_input, config = fake_graph.calls[0]
    assert config == {
        "configurable": {"thread_id": "main-thread-1"},
        "recursion_limit": 42,
    }
    message = graph_input["messages"][0]
    assert "agent.run.finished" not in message.content
    assert "resume.pdf_parse" in message.content
    assert "success" in message.content
    assert "doc-1" in message.content


def test_webhook_falls_back_to_protocol_thread_for_main_graph(
    fake_graph: _FakeGraph,
) -> None:
    client = TestClient(api.app)

    response = client.post(
        "/api/webhooks/agent-run",
        json={
            "thread_id": "protocol-thread-9",
            "assistant_id": "resume.pdf_parse",
            "status": "error",
            "error": "ValueError: bad pdf",
        },
    )

    assert response.status_code == 200
    assert response.json()["thread_id"] == "protocol-thread-9"
    _input, config = fake_graph.calls[0]
    assert config["configurable"]["thread_id"] == "protocol-thread-9"


def test_webhook_requires_protocol_api_key_when_configured(
    fake_graph: _FakeGraph, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = api.Settings(
        _env_file=None,
        protocol_api_key="secret",
        agent_recursion_limit=42,
    )
    monkeypatch.setattr(api, "get_settings", lambda: settings)
    client = TestClient(api.app)
    payload = {"thread_id": "t-1", "assistant_id": "resume.pdf_parse", "status": "success"}

    assert client.post("/api/webhooks/agent-run", json=payload).status_code == 401
    assert (
        client.post(
            "/api/webhooks/agent-run",
            json=payload,
            headers={"Authorization": "Bearer secret"},
        ).status_code
        == 200
    )
    assert len(fake_graph.calls) == 1


def test_webhook_returns_502_when_main_graph_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = _FakeGraph(error=RuntimeError("graph down"))
    settings = api.Settings(_env_file=None, protocol_api_key="", agent_recursion_limit=42)
    monkeypatch.setattr(api, "get_settings", lambda: settings)
    monkeypatch.setattr(api, "get_main_graph", lambda: graph)
    client = TestClient(api.app)

    response = client.post(
        "/api/webhooks/agent-run",
        json={"thread_id": "t-1", "assistant_id": "resume.pdf_parse", "status": "success"},
    )

    assert response.status_code == 502
    assert "Main agent invocation failed" in response.json()["detail"]


def test_webhook_validates_required_thread_id(fake_graph: _FakeGraph) -> None:
    client = TestClient(api.app)

    response = client.post(
        "/api/webhooks/agent-run",
        json={"assistant_id": "resume.pdf_parse", "status": "success"},
    )

    assert response.status_code == 422
    assert fake_graph.calls == []
