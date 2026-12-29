"""Resume business examples: one synchronous and one asynchronous declaration.

A business registers in exactly one mode: either ``subagents`` (local deepagents
``SubAgent`` / ``CompiledSubAgent``) or ``async_subagents`` (background
``AsyncSubAgent``), never both. The two classes below are alternative
implementations of the same ``resume`` business; register whichever mode the
deployment needs (the default registry currently registers the async one).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from deepagents import AsyncSubAgent, CompiledSubAgent

from compony_agents.settings import get_settings
from compony_agents.subagents.business import Business
from compony_agents.subagents.resume.parser import create_resume_parser_subagent

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel
    from langgraph.types import Checkpointer


class ResumeSyncBusiness(Business):
    """Synchronous example: wraps the resume PDF workflow as a local subagent.

    ``create_subagents`` returns a native ``CompiledSubAgent`` built from the
    resume parser graph, which the Supervisor delegates to through the ``task``
    tool. A declarative ``Business.subagents`` array (or ``self.subagent(...)``)
    works the same way when no runtime model/checkpointer is required.
    """

    name = "resume"
    description = "Resume intake, parsing, search, and candidate management (synchronous)."

    def create_subagents(
        self,
        model: BaseChatModel,
        *,
        checkpointer: Checkpointer | None = None,
    ) -> list[CompiledSubAgent]:
        settings = get_settings()
        return [
            create_resume_parser_subagent(
                model=model,
                allowed_file_root=settings.resume.file_dir,
                checkpointer=checkpointer,
            )
        ]


class ResumeAsyncBusiness(Business):
    """Asynchronous example: one background subagent served by its own server.

    The business only declares the native ``AsyncSubAgent``; the protocol server
    handler for ``resume.pdf_parse`` lives in
    ``protocol_server/servers/resume_pdf_parse.py``. The empty ``webhook`` opts
    into completion callbacks; ``BusinessRegistry`` resolves it to
    ``RESUME_WEBHOOK_URL`` / ``AGENT_WEBHOOK_URL`` at assembly time.
    """

    name = "resume"
    description = "Resume intake, parsing, search, and candidate management."

    async_subagents = (
        AsyncSubAgent(
            name="resume-async-pdf-parse",
            description="Parse one resume PDF in the background and store the candidate.",
            graph_id="resume.pdf_parse",
            webhook=""
        ),
    )


# Backward-compatible name for the registered async business.
ResumeBusiness = ResumeAsyncBusiness
