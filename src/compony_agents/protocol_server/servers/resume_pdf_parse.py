"""Protocol server process for the ``resume.pdf_parse`` async subagent.

Run as its own process:

    python -m compony_agents.protocol_server.servers.resume_pdf_parse
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from compony_agents.protocol_server.interface import SubagentServer
from compony_agents.protocol_server.server import run_server
from compony_agents.subagents.resume.parser import create_resume_parser_graph

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel
    from langgraph.types import Checkpointer

    from compony_agents.protocol_server.interface import RunHandler
    from compony_agents.settings import Settings


class ResumePdfParseServer(SubagentServer):
    graph_id = "resume.pdf_parse"

    def create_handler(
        self,
        model: BaseChatModel,
        checkpointer: Checkpointer | None,
        settings: Settings,
    ) -> RunHandler:
        allowed_file_root = settings.resume.file_dir
        graph = create_resume_parser_graph(
            model=model,
            checkpointer=checkpointer,
            allowed_file_root=allowed_file_root,
        )

        async def run(payload: dict[str, Any], task_id: str) -> Any:
            file_path = payload.get("file_path")
            if not isinstance(file_path, str) or not file_path:
                raise ValueError("resume.pdf_parse payload requires a file_path.")
            return await graph.ainvoke(
                {"file_path": file_path},
                config={"configurable": {"thread_id": task_id}},
            )

        return run


def main() -> None:
    """Start only the resume protocol server in this process."""
    run_server(ResumePdfParseServer())


if __name__ == "__main__":
    main()
