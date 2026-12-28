"""End-to-end smoke test for the resume business MCP service (CRUD lifecycle).

Connects through MCPAdapter, verifies the five resume tools are exposed, then
creates a temporary candidate, reads it, searches for it, updates it, and
deletes it (unless --keep is set).

Requirements: resume-mcp (and its PostgreSQL database) is running, usually via
`docker compose up -d postgres resume-mcp litellm`.

Example:
    uv run python scripts/smoke_resume_mcp.py \
        --url http://localhost:4000/resume_mcp/mcp \
        --api-key "$LITELLM_MASTER_KEY"
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from typing import Any
from uuid import uuid4

from langchain.mcp import MCPAdapter
from langchain_core.messages import ToolCall, ToolMessage

DEFAULT_URL = "http://localhost:4000/resume_mcp/mcp"
EXPECTED_TOOLS = {
    "create_resume",
    "get_resume",
    "search_resumes",
    "update_resume",
    "delete_resume",
}


def _connection(url: str, api_key: str) -> dict[str, Any]:
    headers: dict[str, str] = {}
    if api_key:
        headers["x-litellm-api-key"] = f"Bearer {api_key}"
    return {"mcpServers": {"resume": {"url": url, "headers": headers}}}


def _decode_result(message: Any, tool_name: str) -> Any:
    if not isinstance(message, ToolMessage):
        raise RuntimeError(f"{tool_name}: unexpected result type {type(message).__name__}")
    if message.status != "success":
        raise RuntimeError(f"{tool_name} failed: {message.text}")
    if isinstance(message.artifact, dict) and "structured_content" in message.artifact:
        return message.artifact["structured_content"]
    if not message.text:
        raise RuntimeError(f"{tool_name} returned no content")
    return json.loads(message.text)


async def _call(tools: dict[str, Any], name: str, args: dict[str, Any]) -> Any:
    tool = tools.get(name)
    if tool is None:
        raise RuntimeError(f"MCP server did not expose {name}")
    message = await tool.ainvoke(
        ToolCall(name=name, args=args, id=f"smoke-{uuid4()}", type="tool_call")
    )
    return _decode_result(message, name)


async def _smoke(args: argparse.Namespace) -> None:
    api_key = args.api_key or os.getenv("LITELLM_MASTER_KEY", "")
    email = f"smoke-{uuid4().hex}@example.com"
    candidate = {
        "full_name": "Smoke Test Candidate",
        "email": email,
        "phone": "+1-555-0100",
        "current_title": "Backend Engineer",
        "summary": "Temporary record created by scripts/smoke_resume_mcp.py",
        "years_experience": 3,
        "skills": ["Python"],
    }
    created_id: str | None = None
    deleted = False

    async with MCPAdapter(_connection(args.url, api_key)) as adapter:
        tools_list = await adapter.list_tools()
        tools = {tool.name: tool for tool in tools_list}
        missing = EXPECTED_TOOLS - tools.keys()
        if missing:
            raise SystemExit(f"Missing resume MCP tools: {', '.join(sorted(missing))}")
        print(f"OK tools exposed: {', '.join(sorted(EXPECTED_TOOLS))}")

        try:
            created = await _call(tools, "create_resume", {"resume": candidate})
            created_id = created["id"]
            assert created["email"] == email
            print(f"OK create_resume -> {created_id}")

            fetched = await _call(tools, "get_resume", {"resume_id": created_id})
            assert fetched["id"] == created_id and fetched["email"] == email
            print("OK get_resume")

            found = await _call(tools, "search_resumes", {"query": email, "limit": 5})
            assert any(item["id"] == created_id for item in found)
            print("OK search_resumes")

            updated = await _call(
                tools,
                "update_resume",
                {
                    "resume_id": created_id,
                    "updates": {"current_title": "Senior Backend Engineer"},
                },
            )
            assert updated["current_title"] == "Senior Backend Engineer"
            print("OK update_resume")

            if args.keep:
                print(f"Kept test record: {created_id}")
            else:
                deleted_result = await _call(tools, "delete_resume", {"resume_id": created_id})
                assert deleted_result == {"id": created_id, "status": "deleted"}
                deleted = True
                print("OK delete_resume")
        finally:
            if created_id and not deleted and not args.keep:
                try:
                    await _call(tools, "delete_resume", {"resume_id": created_id})
                    print(f"Cleaned up test record: {created_id}")
                except Exception as error:  # noqa: BLE001 - best-effort cleanup
                    print(f"Warning: cleanup failed for {created_id}: {error}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--url", default=DEFAULT_URL, help=f"MCP endpoint (default: {DEFAULT_URL})")
    parser.add_argument(
        "--api-key",
        default="",
        help="LiteLLM master key, sent as x-litellm-api-key (default: $LITELLM_MASTER_KEY)",
    )
    parser.add_argument(
        "--keep", action="store_true", help="Do not delete the temporary resume record"
    )
    asyncio.run(_smoke(parser.parse_args()))


if __name__ == "__main__":
    main()
