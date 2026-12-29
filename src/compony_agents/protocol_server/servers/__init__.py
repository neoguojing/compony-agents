"""Execution-layer registry mapping ``graph_id`` to business server definitions.

Each business owns its protocol server module (runnable directly with
``python -m <module>``); this registry only records where those definitions live
so discovery/tests can resolve a ``graph_id``. Loading is lazy so starting one
business server process never imports another business's code.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from compony_agents.protocol_server.interface import SubagentServer

# graph_id -> "<module>:<SubagentServer subclass>"
SERVERS: dict[str, str] = {
    "resume.pdf_parse": (
        "compony_agents.protocol_server.servers.resume_pdf_parse:ResumePdfParseServer"
    ),
}


def registered_graph_ids() -> set[str]:
    """All graph ids with a registered business server definition."""
    return set(SERVERS)


def get_server(graph_id: str) -> SubagentServer:
    try:
        target = SERVERS[graph_id]
    except KeyError:
        known = ", ".join(sorted(SERVERS)) or "(none)"
        raise LookupError(
            f"Unknown protocol server graph_id {graph_id!r}. Registered: {known}"
        ) from None
    module_name, class_name = target.split(":", 1)
    module = importlib.import_module(module_name)
    server_class = getattr(module, class_name)
    return server_class()
