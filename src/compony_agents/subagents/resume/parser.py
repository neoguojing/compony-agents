"""Resume-specific PDF parsing graph and subagent factories."""

from collections.abc import Sequence
from pathlib import Path

from deepagents import CompiledSubAgent
from langchain_core.language_models import BaseChatModel
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Checkpointer

from compony_agents.settings import get_settings
from compony_agents.subagents.resume.business import ResumeBusiness
from compony_agents.subagents.resume.mcp_repository import MCPResumeRepository
from compony_agents.subagents.resume.models import ResumeCreate
from compony_agents.subagents.resume.pdf_parser.workflow import (
    BusinessValidator,
    TextExtractor,
    create_pdf_parser_graph,
    create_pdf_parser_subagent,
)
from compony_agents.subagents.resume.validation import validate_resume_business_rules


def create_resume_parser_graph(
    *,
    model: BaseChatModel,
    mcp_url: str | None = None,
    business_validators: Sequence[BusinessValidator] = (),
    min_text_characters: int = 80,
    ocr_language: str = "eng",
    text_extractor: TextExtractor | None = None,
    ocr_extractor: TextExtractor | None = None,
    allowed_file_root: Path | None = None,
    checkpointer: Checkpointer | None = None,
) -> CompiledStateGraph:
    """Create a resume PDF graph that inserts valid records through the resume MCP API."""
    settings = get_settings()
    repository = MCPResumeRepository(
        mcp_url or ResumeBusiness.mcp_url(settings),
        headers={"x-litellm-api-key": f"Bearer {settings.litellm_master_key}"},
    )
    return create_pdf_parser_graph(
        model=model,
        repository=repository,
        schema=ResumeCreate,
        business_validators=(validate_resume_business_rules, *business_validators),
        min_text_characters=min_text_characters,
        ocr_language=ocr_language,
        text_extractor=text_extractor,
        ocr_extractor=ocr_extractor,
        allowed_file_root=allowed_file_root,
        checkpointer=checkpointer,
    )


def create_resume_parser_subagent(
    *,
    model: BaseChatModel,
    mcp_url: str | None = None,
    business_validators: Sequence[BusinessValidator] = (),
    min_text_characters: int = 80,
    ocr_language: str = "eng",
    text_extractor: TextExtractor | None = None,
    ocr_extractor: TextExtractor | None = None,
    allowed_file_root: Path | None = None,
    checkpointer: Checkpointer | None = None,
) -> CompiledSubAgent:
    """Build the async resume subagent that saves parsed records through MCP."""
    settings = get_settings()
    repository = MCPResumeRepository(
        mcp_url or ResumeBusiness.mcp_url(settings),
        headers={"x-litellm-api-key": f"Bearer {settings.litellm_master_key}"},
    )
    return create_pdf_parser_subagent(
        model=model,
        repository=repository,
        schema=ResumeCreate,
        business_validators=(validate_resume_business_rules, *business_validators),
        min_text_characters=min_text_characters,
        ocr_language=ocr_language,
        text_extractor=text_extractor,
        name="resume_parser",
        description=(
            "Extract and validate a resume PDF, then create its candidate record through MCP."
        ),
        ocr_extractor=ocr_extractor,
        allowed_file_root=allowed_file_root,
        checkpointer=checkpointer,
    )
