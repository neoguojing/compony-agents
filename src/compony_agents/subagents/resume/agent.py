"""Resume module subagent factories."""

from pathlib import Path
from uuid import uuid4

from deepagents import CompiledSubAgent
from langchain_core.language_models import BaseChatModel
from langgraph.types import Checkpointer

from compony_agents.agents.dynamic import create_send_fanout_subagent
from compony_agents.settings import get_settings
from compony_agents.subagents.resume import config
from compony_agents.subagents.resume.parser import (
    create_resume_parser_graph,
    create_resume_parser_subagent,
)


def create_resume_subagents(
    *,
    model: BaseChatModel,
    checkpointer: Checkpointer | None = None,
    mcp_url: str | None = None,
    allowed_file_root: Path | None = None,
) -> list[CompiledSubAgent]:
    """Create the resume PDF workflow and bounded batch parser subagents."""
    allowed_file_root = allowed_file_root or config.file_dir(get_settings())
    parser = create_resume_parser_subagent(
        model=model,
        checkpointer=checkpointer,
        mcp_url=mcp_url,
        allowed_file_root=allowed_file_root,
    )
    graph = create_resume_parser_graph(
        model=model,
        checkpointer=checkpointer,
        mcp_url=mcp_url,
        allowed_file_root=allowed_file_root,
    )

    async def parse_one(file_path: str) -> dict[str, object]:
        if not isinstance(file_path, str) or not file_path.strip():
            raise ValueError("Each batch item must be a PDF file path.")
        return await graph.ainvoke(
            {"file_path": file_path},
            config={"configurable": {"thread_id": str(uuid4())}},
        )

    batch_parser = create_send_fanout_subagent(
        name="resume_batch_parser",
        description=(
            "Parse a JSON array of PDF paths concurrently with bounded parallelism. "
            "Each result reports its own outcome."
        ),
        processor=parse_one,
        max_concurrency=4,
        max_items=100,
        checkpointer=checkpointer,
    )
    return [parser, batch_parser]
