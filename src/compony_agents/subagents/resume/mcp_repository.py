"""MCP-backed persistence adapter used by the resume parsing workflow."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from mcp.types import TextContent
from pydantic import BaseModel

from compony_agents.subagents.resume.models import ResumeCreate


class MCPResumeRepository:
    """Persist validated resume data through the private resume MCP service."""

    def __init__(self, server_url: str, *, headers: Mapping[str, str] | None = None):
        self.server_url = server_url
        self.headers = dict(headers or {})

    async def save(self, document: BaseModel, *, source_path: Path) -> str:
        resume = ResumeCreate.model_validate(
            {
                **document.model_dump(mode="json"),
                "source_file_name": source_path.name,
            }
        )
        async with streamablehttp_client(self.server_url, headers=self.headers) as (
            read_stream,
            write_stream,
            _,
        ):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                result = await session.call_tool(
                    "create_resume",
                    arguments={"resume": resume.model_dump(mode="json")},
                )

        if result.isError:
            details = "; ".join(
                block.text for block in result.content if isinstance(block, TextContent)
            )
            raise RuntimeError(f"Resume MCP create_resume failed: {details}")

        record = result.structuredContent
        if record is None:
            text = next(
                (block.text for block in result.content if isinstance(block, TextContent)),
                None,
            )
            if text is None:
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
