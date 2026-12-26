import os
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Self
from uuid import uuid4

import pytest
from pydantic import ValidationError

from compony_agents.subagents.resume import mcp_repository
from compony_agents.subagents.resume.mcp import server as resume_mcp_server
from compony_agents.subagents.resume.mcp.server import mcp as resume_mcp
from compony_agents.subagents.resume.mcp.store import PostgresResumeStore
from compony_agents.subagents.resume.models import ResumeCreate, ResumeUpdate
from compony_agents.subagents.resume.parser import create_resume_parser_graph


def _resume(**overrides: Any) -> dict[str, Any]:
    return {
        "full_name": "  Ada Lovelace  ",
        "email": "ada@example.com",
        "phone": "+1-555-0100",
        "current_title": "Mathematician",
        "summary": "Analytical engine programmer",
        "years_experience": 8,
        "skills": ["Python", "Analysis"],
        "work_experience": [
            {
                "company": "Analytical Engines",
                "title": "Engineer",
                "start_date": "1840-01-01",
                "end_date": "1842-12-31",
            }
        ],
        "education": [{"institution": "University", "degree": "Mathematics"}],
        **overrides,
    }


@pytest.fixture
def postgres_store() -> PostgresResumeStore:
    dsn = os.getenv("RESUME_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set RESUME_TEST_DATABASE_URL to run PostgreSQL integration tests.")
    return PostgresResumeStore(dsn)


def test_resume_store_crud_round_trip_and_search(postgres_store: PostgresResumeStore) -> None:
    store = postgres_store
    unique_email = f"{uuid4()}@example.com"
    record = store.create(
        ResumeCreate.model_validate(_resume(email=unique_email, skills=["Python", "Analysis"]))
    )
    try:
        assert record.full_name == "Ada Lovelace"
        assert record.work_experience[0].start_date == date(1840, 1, 1)
        assert store.get(record.id) == record
        assert [item.id for item in store.search(query=unique_email, skills=["python"])] == [
            record.id
        ]
        assert store.search(skills=["rust"]) == []

        updated = store.update(record.id, ResumeUpdate(current_title="Senior Engineer"))
        assert updated.current_title == "Senior Engineer"
        assert updated.email == "ada@example.com"
        assert updated.updated_at >= record.updated_at

        with pytest.raises(ValueError, match="At least one of email or phone"):
            store.update(record.id, ResumeUpdate(email=None, phone=None))
        assert store.get(record.id) == updated
    finally:
        if store.get(record.id):
            store.delete(record.id)


def test_resume_store_rejects_records_without_contact_details() -> None:
    with pytest.raises(ValueError, match="At least one of email or phone"):
        PostgresResumeStore("postgresql://unused").create(
            ResumeCreate.model_validate(_resume(email=None, phone=None))
        )


def test_resume_model_rejects_bad_email_and_experience_dates() -> None:
    with pytest.raises(ValidationError, match="valid email"):
        ResumeCreate.model_validate(_resume(email="not-an-email"))

    with pytest.raises(ValidationError, match="end_date"):
        ResumeCreate.model_validate(
            _resume(
                work_experience=[
                    {
                        "company": "Example",
                        "title": "Engineer",
                        "start_date": "2022-01-01",
                        "end_date": "2021-01-01",
                    }
                ]
            )
        )


@pytest.mark.asyncio
async def test_resume_mcp_server_exposes_crud_tools() -> None:
    tools = await resume_mcp.list_tools()

    assert {tool.name for tool in tools} == {
        "create_resume",
        "get_resume",
        "search_resumes",
        "update_resume",
        "delete_resume",
    }


@pytest.mark.asyncio
async def test_resume_mcp_tools_execute_crud_operations(
    postgres_store: PostgresResumeStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = postgres_store
    monkeypatch.setattr(resume_mcp_server, "_store", lambda: store)
    unique_email = f"{uuid4()}@example.com"

    await resume_mcp.call_tool(
        "create_resume",
        {"resume": _resume(email=unique_email)},
    )
    [created] = store.search(query=unique_email)
    try:
        assert created.email == "ada@example.com"

        await resume_mcp.call_tool(
            "update_resume",
            {"resume_id": created.id, "updates": {"current_title": "Lead Engineer"}},
        )
        assert store.get(created.id).current_title == "Lead Engineer"
        assert store.search(query="Lead Engineer")[0].id == created.id

        await resume_mcp.call_tool("get_resume", {"resume_id": created.id})
        await resume_mcp.call_tool("delete_resume", {"resume_id": created.id})
        assert store.get(created.id) is None
    finally:
        if store.get(created.id):
            store.delete(created.id)


class _StructuredModel:
    def __init__(self, value: dict[str, Any]) -> None:
        self.value = value

    async def ainvoke(self, _messages: list[object]) -> dict[str, Any]:
        return self.value


class _Model:
    def __init__(self, value: dict[str, Any]) -> None:
        self.structured_model = _StructuredModel(value)

    def with_structured_output(self, _schema: dict[str, Any]) -> _StructuredModel:
        return self.structured_model


class _FakeSession:
    def __init__(self, response: SimpleNamespace, calls: list[tuple[str, dict[str, Any]]]):
        self.response = response
        self.calls = calls

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_exc_info: object) -> None:
        return None

    async def initialize(self) -> None:
        return None

    async def call_tool(self, name: str, *, arguments: dict[str, Any]) -> SimpleNamespace:
        self.calls.append((name, arguments))
        return self.response


@pytest.mark.asyncio
async def test_resume_parser_persists_valid_resume_through_mcp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pdf_path = tmp_path / "candidate.pdf"
    pdf_path.write_bytes(b"%PDF-1.7\n")
    mcp_calls: list[tuple[str, dict[str, Any]]] = []
    response = SimpleNamespace(isError=False, structuredContent={"id": "resume-123"}, content=[])

    transport_headers: list[dict[str, str]] = []

    @asynccontextmanager
    async def fake_transport(_url: str, *, headers: dict[str, str]):
        transport_headers.append(headers)
        yield object(), object(), object()

    monkeypatch.setattr(mcp_repository, "streamablehttp_client", fake_transport)
    monkeypatch.setattr(
        mcp_repository,
        "ClientSession",
        lambda *_streams: _FakeSession(response, mcp_calls),
    )
    graph = create_resume_parser_graph(
        model=_Model(_resume()),  # type: ignore[arg-type]
        mcp_url="http://resume-mcp.test/mcp",
        min_text_characters=10,
        text_extractor=lambda _path: "Candidate resume text with enough content.",
    )

    result = await graph.ainvoke({"file_path": str(pdf_path)})

    assert result["status"] == "saved"
    assert result["document_id"] == "resume-123"
    assert mcp_calls[0][0] == "create_resume"
    assert mcp_calls[0][1]["resume"]["full_name"] == "Ada Lovelace"
    assert mcp_calls[0][1]["resume"]["source_file_name"] == "candidate.pdf"
    assert transport_headers == [{"x-litellm-api-key": "Bearer local-dev-master-key-change-this"}]


@pytest.mark.asyncio
async def test_resume_parser_sends_invalid_contact_data_to_review(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pdf_path = tmp_path / "no-contact.pdf"
    pdf_path.write_bytes(b"%PDF-1.7\n")
    mcp_calls: list[tuple[str, dict[str, Any]]] = []

    @asynccontextmanager
    async def unexpected_transport(_url: str, *, headers: dict[str, str]):
        pytest.fail("Invalid resumes must not call the MCP persistence service.")
        yield object(), object(), object()

    monkeypatch.setattr(mcp_repository, "streamablehttp_client", unexpected_transport)
    graph = create_resume_parser_graph(
        model=_Model(_resume(email=None, phone=None)),  # type: ignore[arg-type]
        mcp_url="http://resume-mcp.test/mcp",
        min_text_characters=10,
        text_extractor=lambda _path: "Candidate resume text with enough content.",
    )

    result = await graph.ainvoke({"file_path": str(pdf_path)})

    assert result["status"] == "needs_review"
    assert result["attempts"] == 3
    assert result["validation_errors"] == ["At least one of email or phone must be extracted."]
    assert mcp_calls == []
