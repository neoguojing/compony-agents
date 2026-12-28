"""Independent protocol servers, one per async subagent graph id."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from compony_agents.protocol_server.servers.resume_pdf_parse import ResumePdfParseServer

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel
    from langgraph.types import Checkpointer

    from compony_agents.protocol_server.server import RunHandler
    from compony_agents.settings import Settings


@dataclass(frozen=True)
class SubagentServer:
    """Factory that builds the run handler for one async subagent."""

    graph_id: str
    create_handler: Callable[[BaseChatModel, Checkpointer | None, Settings], RunHandler]

    def build_handler(
        self,
        model: BaseChatModel,
        checkpointer: Checkpointer | None,
        settings: Settings,
    ) -> RunHandler:
        return self.create_handler(model, checkpointer, settings)


def _register(server_class: type) -> SubagentServer:
    server = server_class()
    return SubagentServer(server.graph_id, server.create_handler)


SERVERS: dict[str, SubagentServer] = {
    server.graph_id: server for server in (_register(ResumePdfParseServer),)
}


def get_server(graph_id: str) -> SubagentServer:
    try:
        return SERVERS[graph_id]
    except KeyError:
        known = ", ".join(sorted(SERVERS)) or "(none)"
        raise LookupError(
            f"Unknown protocol server graph_id {graph_id!r}. Registered: {known}"
        ) from None
