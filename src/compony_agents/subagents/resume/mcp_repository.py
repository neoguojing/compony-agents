"""MCP-backed persistence adapter used by the resume parsing workflow."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from uuid import uuid4

from langchain_core.messages import ToolCall, ToolMessage
from langchain_core.tools import BaseTool
from pydantic import BaseModel

from compony_agents.agents.mcp import load_mcp_tools
from compony_agents.subagents.resume.models import ResumeCreate


class MCPResumeRepository:
    """Persist validated resume data through the private resume MCP service."""

    def __init__(self, server_url: str, *, headers: Mapping[str, str] | None = None):
        self.server_url = server_url
        self.headers = dict(headers or {})
        self._create_resume_tool: BaseTool | None = None

    def _connection(self) -> dict[str, Any]:
        return {
            "mcpServers": {
                "resume": {
                    "url": self.server_url,
                    "headers": self.headers,
                }
            }
        }

    async def _get_create_resume_tool(self) -> BaseTool:
        if self._create_resume_tool is None:
            tools = await load_mcp_tools(self._connection(), ["create_resume"])
            self._create_resume_tool = tools[0]
        return self._create_resume_tool

    async def save(self, document: BaseModel, *, source_path: Path) -> str:
        resume = ResumeCreate.model_validate(
            {
                **document.model_dump(mode="json"),
                "source_file_name": source_path.name,
            }
        )
        tool = await self._get_create_resume_tool()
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
