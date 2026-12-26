"""Durable background-task handlers for the resume domain."""

import json
from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.language_models import BaseChatModel
from langgraph.types import Checkpointer

from compony_agents.settings import get_settings
from compony_agents.subagents.resume import config
from compony_agents.subagents.resume.agent import create_resume_subagents
from compony_agents.subagents.resume.parser import create_resume_parser_graph

TaskHandler = Callable[[dict[str, Any], str], Awaitable[Any]]


def create_resume_task_handlers(
    model: BaseChatModel,
    checkpointer: Checkpointer | None,
) -> dict[str, TaskHandler]:
    """Create the resume PDF and batch handlers used by the shared task worker."""
    settings = get_settings()
    allowed_file_root = config.file_dir(settings)
    resume_graph = create_resume_parser_graph(
        model=model,
        checkpointer=checkpointer,
        allowed_file_root=allowed_file_root,
    )
    resume_subagents = create_resume_subagents(
        model=model,
        checkpointer=checkpointer,
        allowed_file_root=allowed_file_root,
    )
    batch_parser = next(
        subagent["runnable"]
        for subagent in resume_subagents
        if subagent["name"] == "resume_batch_parser"
    )

    async def parse_resume_pdf(payload: dict[str, Any], task_id: str) -> dict[str, Any]:
        file_path = payload.get("file_path")
        if not isinstance(file_path, str) or not file_path:
            raise ValueError("resume.pdf_parse payload requires a file_path.")
        return await resume_graph.ainvoke(
            {"file_path": file_path},
            config={"configurable": {"thread_id": task_id}},
        )

    async def parse_resume_batch(payload: dict[str, Any], task_id: str) -> dict[str, Any]:
        file_paths = payload.get("file_paths")
        if not isinstance(file_paths, list) or not all(
            isinstance(file_path, str) for file_path in file_paths
        ):
            raise ValueError("resume.batch_parse payload requires a list of file_paths.")
        return await batch_parser.ainvoke(
            {"messages": [{"role": "user", "content": json.dumps(file_paths)}]},
            config={"configurable": {"thread_id": task_id}},
        )

    return {
        "resume.pdf_parse": parse_resume_pdf,
        "resume.batch_parse": parse_resume_batch,
    }
