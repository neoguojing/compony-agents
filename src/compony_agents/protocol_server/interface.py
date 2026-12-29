"""Public interface for business-owned Agent Protocol servers.

The platform owns the generic Agent Protocol endpoints and lifecycle
(``server.py``); each business provides a :class:`SubagentServer` subclass in
``protocol_server/servers/<name>.py`` with its own process entry point
(``if __name__ == "__main__"``). Business servers register their execution
handler through :meth:`SubagentServer.create_handler`; the platform passes the
model, checkpointer and settings in at startup.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any, ClassVar

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel
    from langgraph.types import Checkpointer

    from compony_agents.settings import Settings

RunHandler = Callable[[dict[str, Any], str], Awaitable[Any]]


class SubagentServer(ABC):
    """Execution handler hosted by one independent protocol server process."""

    #: Agent Protocol ``assistant_id`` hosted by this server; also namespaced
    #: ``<business_id>.<workflow>`` so bind config resolves the business prefix.
    graph_id: ClassVar[str]

    @property
    def business_id(self) -> str:
        """Business namespace prefix of :attr:`graph_id`."""
        return self.graph_id.split(".", 1)[0]

    @abstractmethod
    def create_handler(
        self,
        model: BaseChatModel,
        checkpointer: Checkpointer | None,
        settings: Settings,
    ) -> RunHandler:
        """Build the run handler for this business's background graph."""
