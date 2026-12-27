"""Resume business: one class declaring its complete capability surface."""

from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langgraph.types import Checkpointer

from compony_agents.settings import get_settings
from compony_agents.subagents.business import Business, TaskHandler
from compony_agents.subagents.spec import SubagentSpec


class ResumeBusiness(Business):
    """Resume intake, parsing, search, and candidate management."""

    name = "resume"
    description = "Resume intake, parsing, search, and candidate management."
    memory_enabled = True
    subagents = (
        SubagentSpec(
            name="resume_parser",
            description="Parse one resume PDF into a validated candidate record.",
            mode="workflow",  # deterministic DAG: extract → validate → guard → store
            background=True,
            graph_id="resume.pdf_parse",
            async_name="resume-async-pdf-parse",
            async_description=("Parse one resume PDF in the background and store the candidate."),
        ),
    )
    mcp_server = "resume"
    mcp_tools = (
        "create_resume",
        "get_resume",
        "search_resumes",
        "update_resume",
        "delete_resume",
    )

    # Local-development fallbacks; deployments override via RESUME_* env.
    DEFAULTS = {
        "mcp_url": "http://localhost:4000/resume_mcp/mcp",
        "database_url": "postgresql://admin:123456@localhost:5432/resumes",
    }

    @classmethod
    def _namespace(cls, settings: Any) -> Any:
        return settings.business(cls.name)  # type: ignore[attr-defined]

    @classmethod
    def mcp_url(cls, settings: Any, default: str | None = None) -> str:
        return cls._namespace(settings).get(
            "mcp_url",
            cls.DEFAULTS["mcp_url"] if default is None else default,
        )

    @classmethod
    def database_url(cls, settings: Any, default: str | None = None) -> str:
        return cls._namespace(settings).get(
            "database_url",
            cls.DEFAULTS["database_url"] if default is None else default,
        )

    @classmethod
    def file_dir(cls, settings: Any) -> Path | None:
        return cls._namespace(settings).get_path("file_dir")

    def mcp_connection(self, settings: Any) -> dict[str, Any]:
        """MCP connection declaration (``RESUME_MCP_URL`` env namespace; no config file)."""
        return {
            "mcpServers": {
                self.mcp_server: {
                    "url": self.mcp_url(settings),
                    "headers": {
                        "x-litellm-api-key": f"Bearer {getattr(settings, 'litellm_master_key', '')}"
                    },
                }
            }
        }

    def task_handlers(
        self,
        model: BaseChatModel,
        checkpointer: Checkpointer | None,
    ) -> dict[str, TaskHandler]:
        """Assistant-id -> async handler, served by this business's protocol server."""
        from compony_agents.subagents.resume.parser import create_resume_parser_graph

        settings = get_settings()
        resume_graph = create_resume_parser_graph(
            model=model,
            checkpointer=checkpointer,
            allowed_file_root=self.file_dir(settings),
        )

        async def parse_resume_pdf(payload: dict[str, Any], task_id: str) -> dict[str, Any]:
            file_path = payload.get("file_path")
            if not isinstance(file_path, str) or not file_path:
                raise ValueError("resume.pdf_parse payload requires a file_path.")
            return await resume_graph.ainvoke(
                {"file_path": file_path},
                config={"configurable": {"thread_id": task_id}},
            )

        return {
            "resume.pdf_parse": parse_resume_pdf,
        }

    def build_mcp_server(self) -> Any:
        """Return a fresh resume FastMCP; run standalone in its own service."""
        from compony_agents.subagents.resume.mcp.server import build_server

        return build_server()
