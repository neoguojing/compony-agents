"""Resume-specific PDF parsing graph and subagent factories."""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from uuid import uuid4

from deepagents import CompiledSubAgent
from langchain.mcp import MCPAdapter
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import ToolCall, ToolMessage
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Checkpointer
from pydantic import BaseModel

from compony_agents.settings import Settings, get_settings
from compony_agents.subagents.resume.models import ResumeCreate
from compony_agents.subagents.resume.pdf_parser.workflow import (
    BusinessValidator,
    TextExtractor,
    create_pdf_parser_graph,
    create_pdf_parser_subagent,
)
from compony_agents.subagents.resume.validation import validate_resume_business_rules

DEFAULT_MCP_URL = "http://localhost:4000/resume_mcp/mcp"


def _resume_mcp_url(settings: Settings) -> str:
    return settings.business("resume").get("mcp_url", DEFAULT_MCP_URL)


class MCPResumeRepository:
    """Persist resume records through the resume MCP server using MCPAdapter."""

    def __init__(self, server_url: str, *, headers: Mapping[str, str] | None = None):
        self.server_url = server_url
        self.headers = dict(headers or {})

    def _connection(self) -> dict[str, Any]:
        return {
            "mcpServers": {
                "resume": {
                    "url": self.server_url,
                    "headers": self.headers,
                }
            }
        }

    async def save(self, document: BaseModel, *, source_path: Path) -> str:
        resume = ResumeCreate.model_validate(
            {
                **document.model_dump(mode="json"),
                "source_file_name": source_path.name,
            }
        )
        async with MCPAdapter(self._connection()) as adapter:
            tools = await adapter.list_tools()
            by_name = {tool.name: tool for tool in tools}
            tool = by_name.get("resume_mcp-create_resume")
            if tool is None:
                raise RuntimeError("Resume MCP server did not expose the create_resume tool.")
            message = await tool.ainvoke(
                ToolCall(
                    name="create_resume",
                    args={"resume": resume.model_dump(mode="json")},
                    id=f"create-resume-{uuid4()}",
                    type="tool_call",
                )
            )
        if not isinstance(message, ToolMessage):
            raise RuntimeError("Resume MCP create_resume returned an unexpected result.")
        if message.status != "success":
            raise RuntimeError(f"Resume MCP create_resume failed: {message.text}")

        record: Any = None
        if isinstance(message.artifact, dict):
            record = message.artifact.get("structured_content")
        if record is None:
            text = message.text
            if not text:
                raise RuntimeError("Resume MCP create_resume returned no structured result.")
            try:
                record = json.loads(text)
            except json.JSONDecodeError as error:
                raise RuntimeError(
                    "Resume MCP create_resume returned an invalid JSON result."
                ) from error

        resume_id: Any = record.get("id") if isinstance(record, dict) else None
        if not isinstance(resume_id, str) or not resume_id:
            raise RuntimeError("Resume MCP create_resume response omitted the record id.")
        return resume_id


def _build_repository(mcp_url: str | None) -> MCPResumeRepository:
    settings = get_settings()
    return MCPResumeRepository(
        mcp_url or _resume_mcp_url(settings),
        headers={"x-litellm-api-key": f"Bearer {settings.litellm_master_key}"},
    )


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
    return create_pdf_parser_graph(
        model=model,
        repository=_build_repository(mcp_url),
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
    """Build the compiled resume subagent that saves parsed records through MCP."""
    return create_pdf_parser_subagent(
        model=model,
        repository=_build_repository(mcp_url),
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
