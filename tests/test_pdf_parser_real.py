"""Tests that exercise the real PDF extraction paths (pypdf / PyMuPDF fixtures).

Unlike test_pdf_parser.py, which injects fake text extractors, these tests build
actual PDF files so the production ``_extract_pdf_text`` / OCR routing logic runs
end to end. The LLM stays faked so the suite is deterministic and offline.
"""

from pathlib import Path
from typing import Any

import pymupdf
import pytest
from test_pdf_parser import FakeModel, FakeRepository, _document

from compony_agents.subagents.resume.pdf_parser import ParsedPDFDocument, create_pdf_parser_graph
from compony_agents.subagents.resume.pdf_parser.workflow import _extract_pdf_text

LONG_TEXT = (
    "Quarterly financial report. Revenue increased by twelve percent year over year "
    "while operating costs stayed flat across all regions."
)


def _write_text_pdf(path: Path, lines: list[str]) -> Path:
    """Create a real text-based PDF with PyMuPDF (one insert_text line per entry)."""
    with pymupdf.open() as document:
        page = document.new_page()
        for index, line in enumerate(lines):
            page.insert_text((72, 72 + index * 16), line)
        document.save(path)
    return path


def _write_blank_pdf(path: Path) -> Path:
    """Create a real PDF page that carries no extractable text (simulates a scan)."""
    with pymupdf.open() as document:
        page = document.new_page()
        page.draw_rect(pymupdf.Rect(50, 50, 300, 200), color=(0, 0, 1), fill=(0.8, 0.8, 1))
        document.save(path)
    return path


def _write_encrypted_pdf(path: Path) -> Path:
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), "Secret content")
        document.save(
            path,
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw="owner",
            user_pw="user",
        )
    return path


def test_extract_pdf_text_reads_a_real_pdf(tmp_path: Path) -> None:
    path = _write_text_pdf(tmp_path / "report.pdf", ["Quarterly report", LONG_TEXT])

    text = _extract_pdf_text(path)

    assert "Quarterly report" in text
    assert "Revenue increased by twelve percent" in text


def test_extract_pdf_text_rejects_encrypted_pdf(tmp_path: Path) -> None:
    path = _write_encrypted_pdf(tmp_path / "secret.pdf")

    with pytest.raises(ValueError, match="Encrypted PDF"):
        _extract_pdf_text(path)


@pytest.mark.asyncio
async def test_graph_end_to_end_with_a_real_pdf(tmp_path: Path) -> None:
    path = _write_text_pdf(tmp_path / "invoice.pdf", ["Invoice 2026-001", LONG_TEXT])
    repository = FakeRepository()
    graph = create_pdf_parser_graph(
        model=FakeModel([_document(document_type="invoice", title="Invoice 2026-001")]),  # type: ignore[arg-type]
        repository=repository,
        allowed_file_root=tmp_path,
    )

    result = await graph.ainvoke({"file_path": str(path)})

    assert result["status"] == "saved"
    assert result["ocr_used"] is False
    assert "Revenue increased" in result["text"]
    assert isinstance(repository.saved[0][0], ParsedPDFDocument)


@pytest.mark.asyncio
async def test_graph_falls_back_to_ocr_for_text_free_pdf(tmp_path: Path) -> None:
    path = _write_blank_pdf(tmp_path / "scan.pdf")
    graph = create_pdf_parser_graph(
        model=FakeModel([_document()]),  # type: ignore[arg-type]
        repository=FakeRepository(),
        ocr_extractor=lambda _path: "OCR recovered the scanned invoice totals.",
    )

    result = await graph.ainvoke({"file_path": str(path)})

    assert result["status"] == "saved"
    assert result["ocr_used"] is True


@pytest.mark.asyncio
async def test_amount_without_currency_needs_review(tmp_path: Path) -> None:
    path = _write_text_pdf(tmp_path / "bill.pdf", [LONG_TEXT])
    repository = FakeRepository()
    failing = _document(amount="100.50")
    graph = create_pdf_parser_graph(
        model=FakeModel([failing, failing, failing]),  # type: ignore[arg-type]
        repository=repository,
    )

    result = await graph.ainvoke({"file_path": str(path)})

    assert result["status"] == "needs_review"
    assert "currency is required when amount is present" in result["validation_errors"]
    assert repository.saved == []


@pytest.mark.asyncio
async def test_malformed_currency_code_needs_review(tmp_path: Path) -> None:
    path = _write_text_pdf(tmp_path / "bill.pdf", [LONG_TEXT])
    failing = _document(amount="20.00", currency="USD_DOLLARS")
    graph = create_pdf_parser_graph(
        model=FakeModel([failing, failing, failing]),  # type: ignore[arg-type]
        repository=FakeRepository(),
    )

    result = await graph.ainvoke({"file_path": str(path)})

    assert result["status"] == "needs_review"
    assert "currency must be a three-letter currency code" in result["validation_errors"]


@pytest.mark.asyncio
async def test_async_business_validator_is_awaited(tmp_path: Path) -> None:
    path = _write_text_pdf(tmp_path / "bill.pdf", [LONG_TEXT])
    seen: list[Any] = []

    async def reject_everything(document: Any) -> list[str]:
        seen.append(document)
        return ["business rule: amount must be reviewed manually"]

    graph = create_pdf_parser_graph(
        model=FakeModel([_document(amount="1.0", currency="USD")] * 3),  # type: ignore[arg-type]
        repository=FakeRepository(),
        business_validators=[reject_everything],
    )

    result = await graph.ainvoke({"file_path": str(path)})

    assert result["status"] == "needs_review"
    assert len(seen) == 3
    assert "business rule: amount must be reviewed manually" in result["validation_errors"]


@pytest.mark.asyncio
async def test_graph_reports_missing_file(tmp_path: Path) -> None:
    graph = create_pdf_parser_graph(
        model=FakeModel([]),  # type: ignore[arg-type]
        repository=FakeRepository(),
    )

    with pytest.raises(FileNotFoundError, match="does not exist"):
        await graph.ainvoke({"file_path": str(tmp_path / "absent.pdf")})
