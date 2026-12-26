"""Async carrier backends — who runs a background subagent.

``SubagentSpec.background`` states a *need*: the subagent must execute outside the
request cycle, durably, and be pollable. It does not name the service that meets that
need. This module is the seam: a backend turns a background declaration into the
``AsyncSubAgent`` spec the supervisor hands to deepagents, and adding a carrier
implementation never touches a business.

``agent_protocol`` (the self-hosted Agent Protocol server in ``protocol_server/``) is
the default and currently the only shipped backend — an implementation detail of the
platform, not part of the business contract. A business that needs a different carrier
sets ``ASYNC_BACKEND`` (whole business) or ``backend=`` on one spec; tests register a
stand-in to prove the seam is real.
"""

from __future__ import annotations

from typing import Any, Protocol

from compony_agents.subagents.spec import ASYNC_PASSTHROUGH

DEFAULT_BACKEND = "agent_protocol"


class AsyncBackend(Protocol):
    """A carrier that can run background subagents for a business."""

    name: str

    def resolve(self, business_id: str, assistant: dict[str, Any], settings: Any) -> Any:
        """Return an ``AsyncSubAgent`` spec, or ``None`` to skip this assistant.

        ``None`` is a deployment answer, not an error: a carrier that is not wired up
        (no endpoint configured) leaves the subagent out of the supervisor's tool
        surface instead of registering a tool that can only fail.
        """
        ...


class AgentProtocolBackend:
    """Background runs on a self-hosted Agent Protocol server.

    Endpoint resolution is per business, so one deployment can run N isolated
    servers (``<BIZ>_PROTOCOL_URL``) or one multi-tenant server
    (``PROTOCOL_SHARED_URL``) without a business knowing which it is in.
    """

    name = DEFAULT_BACKEND

    def resolve(self, business_id: str, assistant: dict[str, Any], settings: Any) -> Any:
        # Required native AsyncSubAgent fields, then deployment-resolved transport.
        spec: dict[str, Any] = {
            "name": assistant["name"],
            "description": assistant["description"],
            "graph_id": assistant["graph_id"],
        }
        # Business-declared native fields (mode/update_strategy/webhook/notify_parent)
        # are forwarded untouched: this layer resolves *where* it runs, never redefines
        # what deepagents means by them.
        for key in ASYNC_PASSTHROUGH:
            if key in assistant:
                spec[key] = assistant[key]
        url = _protocol_url(settings, business_id)
        if url:
            spec["url"] = url
        api_key = getattr(settings, "protocol_api_key", "") or ""
        if api_key:
            spec["headers"] = {"Authorization": f"Bearer {api_key}"}
        return spec


def _protocol_url(settings: Any, business_id: str) -> str:
    resolver = getattr(settings, "business_protocol_url", None)
    if callable(resolver):
        return resolver(business_id) or ""
    # Settings stub (unit tests) without the business env namespace.
    return getattr(settings, "agent_protocol_url", "") or ""


BACKENDS: dict[str, AsyncBackend] = {DEFAULT_BACKEND: AgentProtocolBackend()}


def register_backend(backend: AsyncBackend) -> AsyncBackend:
    """Install a carrier implementation (idempotent per name; last one wins)."""
    BACKENDS[backend.name] = backend
    return backend


def get_backend(name: str) -> AsyncBackend:
    backend = BACKENDS.get(name)
    if backend is None:
        known = ", ".join(sorted(BACKENDS)) or "(none)"
        raise LookupError(
            f"Unknown async backend {name!r}. Registered: {known}. "
            f"Register it with subagents.backends.register_backend()."
        )
    return backend


def build_async_subagents(module: Any, settings: Any) -> list[Any]:
    """Turn a business's background declarations into supervisor-visible specs.

    This is the only place that couples a background subagent to a carrier, so the
    business surface stays free of protocol-server knowledge.
    """
    business_id = getattr(module, "NAME", "")
    default_backend = getattr(module, "ASYNC_BACKEND", DEFAULT_BACKEND) or DEFAULT_BACKEND
    specs: list[Any] = []
    for assistant in getattr(module, "ASYNC_ASSISTANTS", ()) or ():
        backend = get_backend(assistant.get("backend") or default_backend)
        spec = backend.resolve(business_id, assistant, settings)
        if spec is not None:
            specs.append(spec)
    return specs


def hosted_graph_ids(module: Any) -> set[str]:
    """Graph ids this business expects a carrier to serve."""
    return {assistant["graph_id"] for assistant in getattr(module, "ASYNC_ASSISTANTS", ()) or ()}
