import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from compony_agents.subagents.resume.pdf_parser import (
    ParsedPDFDocument,
    create_pdf_parser_graph,
    create_pdf_parser_subagent,
)


class FakeStructuredModel:
    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = iter(responses)
        self.calls = 0

    async def ainvoke(self, _messages: list[object]) -> dict[str, Any]:
        self.calls += 1
        return next(self.responses)


class FakeModel:
    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.structured = FakeStructuredModel(responses)

    def with_structured_output(self, _schema: type[ParsedPDFDocument]) -> FakeStructuredModel:
        return self.structured


class FakeRepository:
    def __init__(self) -> None:
        self.saved: list[tuple[ParsedPDFDocument, Path]] = []

    async def save(self, document: ParsedPDFDocument, *, source_path: Path) -> str:
        self.saved.append((document, source_path))
        return "record-1"


def _document(**overrides: Any) -> dict[str, Any]:
    return {
        "document_type": "report",
        "title": "Quarterly report",
        "summary": "Revenue increased.",
        **overrides,
    }


def _write_pdf_marker(directory: Path) -> Path:
    path = directory / "report.pdf"
    path.write_bytes(b"%PDF-1.7\n")
    return path


@pytest.mark.asyncio
async def test_graph_uses_pdf_text_and_persists_valid_document(tmp_path: Path) -> None:
    path = _write_pdf_marker(tmp_path)
    repository = FakeRepository()
    model = FakeModel([_document()])
    ocr_calls = 0

    def unexpected_ocr(_path: Path) -> str:
        nonlocal ocr_calls
        ocr_calls += 1
        return ""

    graph = create_pdf_parser_graph(
        model=model,  # type: ignore[arg-type]
        repository=repository,
        min_text_characters=10,
        text_extractor=lambda _path: "This extracted text is long enough.",
        ocr_extractor=unexpected_ocr,
    )

    result = await graph.ainvoke({"file_path": str(path)})

    assert result["status"] == "saved"
    assert result["document_id"] == "record-1"
    assert result["ocr_used"] is False
    assert model.structured.calls == 1
    assert ocr_calls == 0
    assert repository.saved[0][1] == path.resolve()


@pytest.mark.asyncio
async def test_graph_uses_ocr_retries_twice_then_requests_review(tmp_path: Path) -> None:
    path = _write_pdf_marker(tmp_path)
    repository = FakeRepository()
    model = FakeModel([_document(summary=""), _document(summary=""), _document(summary="")])
    graph = create_pdf_parser_graph(
        model=model,  # type: ignore[arg-type]
        repository=repository,
        min_text_characters=10,
        text_extractor=lambda _path: "x",
        ocr_extractor=lambda _path: "OCR extracted document text.",
    )

    result = await graph.ainvoke({"file_path": str(path)})

    assert result["status"] == "needs_review"
    assert result["ocr_used"] is True
    assert result["attempts"] == 3
    assert result["validation_errors"] == ["summary: String should have at least 1 character"]
    assert model.structured.calls == 3
    assert repository.saved == []


@pytest.mark.asyncio
async def test_subagent_runs_graph_asynchronously_and_returns_result_json(
    tmp_path: Path,
) -> None:
    path = _write_pdf_marker(tmp_path)
    subagent = create_pdf_parser_subagent(
        model=FakeModel([_document()]),  # type: ignore[arg-type]
        repository=FakeRepository(),
        min_text_characters=10,
        text_extractor=lambda _path: "This extracted text is long enough.",
    )

    result = await subagent["runnable"].ainvoke({"messages": [HumanMessage(content=str(path))]})

    response = json.loads(result["messages"][0].content)
    assert response["status"] == "saved"
    assert response["document"]["document_type"] == "report"


@pytest.mark.asyncio
async def test_graph_rejects_non_pdf_files(tmp_path: Path) -> None:
    path = tmp_path / "not-a-pdf.pdf"
    path.write_text("not a PDF", encoding="utf-8")
    graph = create_pdf_parser_graph(
        model=FakeModel([]),  # type: ignore[arg-type]
        repository=FakeRepository(),
    )

    with pytest.raises(ValueError, match="valid PDF"):
        await graph.ainvoke({"file_path": str(path)})


@pytest.mark.asyncio
async def test_graph_rejects_files_outside_configured_root(tmp_path: Path) -> None:
    allowed_root = tmp_path / "resumes"
    allowed_root.mkdir()
    path = _write_pdf_marker(tmp_path)
    graph = create_pdf_parser_graph(
        model=FakeModel([]),  # type: ignore[arg-type]
        repository=FakeRepository(),
        allowed_file_root=allowed_root,
    )

    with pytest.raises(ValueError, match="under the configured directory"):
        await graph.ainvoke({"file_path": str(path)})


@pytest.mark.asyncio
async def test_subagent_reports_guard_failures_as_structured_result(tmp_path: Path) -> None:
    # Regression: a rejected path (out of root / missing file) must return a
    # "failed" JSON message instead of raising through the supervisor run.
    allowed_root = tmp_path / "resumes"
    allowed_root.mkdir()
    outside = _write_pdf_marker(tmp_path)
    subagent = create_pdf_parser_subagent(
        model=FakeModel([]),  # type: ignore[arg-type]
        repository=FakeRepository(),
        allowed_file_root=allowed_root,
    )

    result = await subagent["runnable"].ainvoke({"messages": [HumanMessage(content=str(outside))]})
    response = json.loads(result["messages"][0].content)
    assert response["status"] == "failed"
    assert "configured directory" in response["validation_errors"][0]
    assert response["document_id"] is None

    missing = await subagent["runnable"].ainvoke(
        {"messages": [HumanMessage(content=str(allowed_root / "ghost.pdf"))]}
    )
    assert json.loads(missing["messages"][0].content)["status"] == "failed"


@pytest.mark.asyncio
async def test_subagent_forwards_thread_config_to_checkpointer(tmp_path: Path) -> None:
    path = _write_pdf_marker(tmp_path)
    subagent = create_pdf_parser_subagent(
        model=FakeModel([_document()]),  # type: ignore[arg-type]
        repository=FakeRepository(),
        min_text_characters=10,
        text_extractor=lambda _path: "This extracted text is long enough.",
        checkpointer=InMemorySaver(),
    )

    result = await subagent["runnable"].ainvoke(
        {"messages": [HumanMessage(content=str(path))]},
        config={"configurable": {"thread_id": "pdf-subagent-test"}},
    )

    assert json.loads(result["messages"][0].content)["status"] == "saved"
