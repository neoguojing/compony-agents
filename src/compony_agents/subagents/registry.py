"""Explicit business registry: the only place businesses are wired into the platform.

A business is a :class:`~compony_agents.subagents.business.Business` subclass
exposing the contract in ``docs/business-model.md``: ``name``, ``description``,
``subagents`` (the single declaration; ``workflow_map`` and ``async_assistants``
are derived properties), plus ``tools()``, ``workflow_subagents()``,
``task_handlers()``, ``async_subagents()`` and ``build_mcp_server()``. Code is the
registry — nothing is imported dynamically from configuration.

Everything a business must get right is checked here at assembly time, because
with many businesses a wrong declaration no longer fails near its cause: it shows
up as a missing supervisor tool or an ``Unknown assistant`` far away.
"""

import logging
from typing import Any
from urllib.parse import urlsplit

from compony_agents.agents.mcp import mcp_server_url
from compony_agents.subagents.business import Business
from compony_agents.subagents.resume.business import ResumeBusiness

logger = logging.getLogger(__name__)

BUSINESS_CLASSES: tuple[type[Business], ...] = (ResumeBusiness,)
BUSINESSES: dict[str, Business] = {
    business.name: business
    for business in (business_class() for business_class in BUSINESS_CLASSES)
}


def _businesses_for_ids(requested_raw: str, *, error: type[Exception]) -> list[Business]:
    requested = {name.strip() for name in requested_raw.split(",") if name.strip()}
    if not requested or "*" in requested:
        return [BUSINESSES[name] for name in sorted(BUSINESSES)]
    unknown = requested - BUSINESSES.keys()
    if unknown:
        known = ", ".join(sorted(BUSINESSES)) or "(none)"
        raise error(f"Unknown business id(s): {', '.join(sorted(unknown))}. Registered: {known}")
    return [BUSINESSES[name] for name in sorted(requested)]


def enabled_businesses(settings: Any) -> list[Business]:
    """Select businesses via ENABLED_SUBAGENTS ('*' = all registered)."""
    return _businesses_for_ids(
        getattr(settings, "enabled_subagents", "*"),
        error=LookupError,
    )


def synchronous_businesses(businesses: list[Business]) -> list[Business]:
    """Businesses whose subagents are registered under synchronous domain agents."""
    return [business for business in businesses if not business.is_async]


def protocol_businesses(settings: Any) -> list[Business]:
    """Businesses hosted by one Agent Protocol server instance.

    PROTOCOL_BUSINESSES (ids or '*') supersedes the deprecated single-value
    PROTOCOL_BUSINESS. A wildcard selects all async businesses; explicitly
    selecting a synchronous business is a configuration error. Graph ids are business-namespaced
    (``<biz>.<workflow>``), so merged handler registries cannot collide.
    """
    raw = getattr(settings, "protocol_businesses", "")
    if not raw:
        raw = getattr(settings, "protocol_business", "resume") or "resume"
        logger.warning(
            "PROTOCOL_BUSINESS=%s is deprecated; set PROTOCOL_BUSINESSES (ids or '*') "
            "so this instance can host more than one business.",
            raw,
        )
    selected = _businesses_for_ids(raw, error=RuntimeError)
    if "*" in {name.strip() for name in raw.split(",")}:
        async_businesses = [business for business in selected if business.is_async]
        if not async_businesses:
            raise RuntimeError("PROTOCOL_BUSINESSES='*' selected no async businesses to host.")
        return async_businesses
    synchronous = [business.name for business in selected if not business.is_async]
    if synchronous:
        raise RuntimeError(
            "Agent Protocol server can host only async businesses; "
            f"{', '.join(synchronous)} is registered synchronously."
        )
    return selected


def validate_business_contract(business: Business) -> None:
    """Check a business declares a coherent, collision-free subagent surface."""
    business.validate()
    # Touching is_async rejects a declaration that mixes registration modes even when
    # the spec validation is bypassed by a custom Business subclass.
    _ = business.is_async


def validate_business_services(businesses: list[Business], settings: Any) -> None:
    """Fail fast on a broken business contract or an unusable business service config."""
    for business in businesses:
        validate_business_contract(business)
        _validate_mcp_service(business, settings)


def _validate_mcp_service(business: Business, settings: Any) -> None:
    """Require a *usable* MCP endpoint, not merely a non-empty one.

    Presence-only checks are unfalsifiable for a business that ships a development
    default: the value is never empty, so the check can never fire. Shape is what
    actually breaks a deployment (``RESUME_MCP_URL=localhost:4000`` resolves to an
    empty host and fails at the first tool call instead of at startup).
    """
    if not business.mcp_server:
        return
    if not hasattr(settings, "business"):
        return  # stub settings (tests) without the business env namespace
    env_var = f"{business.name.upper()}_MCP_URL"
    connection = business.mcp_connection(settings) or {}
    url = mcp_server_url(connection, business.mcp_server)
    if not url:
        raise RuntimeError(
            f"Business {business.name!r} declares MCP server {business.mcp_server!r} "
            f"but {env_var} is not configured."
        )
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise RuntimeError(
            f"Business {business.name!r} MCP url {url!r} (from {env_var}) is not an "
            f"absolute http(s) URL."
        )
