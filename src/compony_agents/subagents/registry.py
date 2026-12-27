"""Explicit business registry: the only place businesses are wired into the platform.

A business module must expose the contract in ``docs/business-model.md``:
NAME, DESCRIPTION, SUBAGENTS (the single declaration; WORKFLOW_SUBAGENTS and
ASYNC_ASSISTANTS are derived views), tools(), workflow_subagents(),
task_handlers(), async_subagents(), build_mcp_server(). Code is the registry —
nothing is imported dynamically from configuration.

Everything a business must get right is checked here at assembly time, because
with many businesses a wrong declaration no longer fails near its cause: it shows
up as a missing supervisor tool or an ``Unknown assistant`` far away.
"""

import logging
from types import ModuleType
from typing import Any
from urllib.parse import urlsplit

from compony_agents.subagents import spec
from compony_agents.subagents.resume import business as resume_business

logger = logging.getLogger(__name__)

BUSINESSES: dict[str, ModuleType] = {
    resume_business.NAME: resume_business,
}


def _businesses_for_ids(requested_raw: str, *, error: type[Exception]) -> list[ModuleType]:
    requested = {name.strip() for name in requested_raw.split(",") if name.strip()}
    if not requested or "*" in requested:
        return [BUSINESSES[name] for name in sorted(BUSINESSES)]
    unknown = requested - BUSINESSES.keys()
    if unknown:
        known = ", ".join(sorted(BUSINESSES)) or "(none)"
        raise error(f"Unknown business id(s): {', '.join(sorted(unknown))}. Registered: {known}")
    return [BUSINESSES[name] for name in sorted(requested)]


def enabled_businesses(settings: Any) -> list[ModuleType]:
    """Select businesses via ENABLED_SUBAGENTS ('*' = all registered)."""
    return _businesses_for_ids(
        getattr(settings, "enabled_subagents", "*"),
        error=LookupError,
    )


def synchronous_businesses(businesses: list[ModuleType]) -> list[ModuleType]:
    """Businesses whose subagents are registered under synchronous domain agents."""
    return [module for module in businesses if not spec.is_async_business(module)]


def protocol_businesses(settings: Any) -> list[ModuleType]:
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
        async_businesses = [module for module in selected if spec.is_async_business(module)]
        if not async_businesses:
            raise RuntimeError("PROTOCOL_BUSINESSES='*' selected no async businesses to host.")
        return async_businesses
    synchronous = [module.NAME for module in selected if not spec.is_async_business(module)]
    if synchronous:
        raise RuntimeError(
            "Agent Protocol server can host only async businesses; "
            f"{', '.join(synchronous)} is registered synchronously."
        )
    return selected


def validate_business_contract(module: ModuleType) -> None:
    """Check a business declares a coherent, collision-free subagent surface."""
    specs = spec.specs_of(module)
    if not specs:
        # A business may predate SUBAGENTS and still hand-write WORKFLOW_SUBAGENTS /
        # ASYNC_ASSISTANTS; even legacy declarations must select one registration mode.
        spec.is_async_business(module)
        return
    spec.validate_specs(module.NAME, specs)


def validate_business_services(businesses: list[ModuleType], settings: Any) -> None:
    """Fail fast on a broken business contract or an unusable business service config."""
    for module in businesses:
        validate_business_contract(module)
        _validate_mcp_service(module, settings)


def _validate_mcp_service(module: ModuleType, settings: Any) -> None:
    """Require a *usable* MCP endpoint, not merely a non-empty one.

    Presence-only checks are unfalsifiable for a business that ships a development
    default: the value is never empty, so the check can never fire. Shape is what
    actually breaks a deployment (``RESUME_MCP_URL=localhost:4000`` resolves to an
    empty host and fails at the first tool call instead of at startup).
    """
    if not getattr(module, "MCP_SERVER", ""):
        return
    if not hasattr(settings, "business"):
        return  # stub settings (tests) without the business env namespace
    env_var = f"{module.NAME.upper()}_MCP_URL"
    url = module.mcp_connection(settings).get("url", "")
    if not url:
        raise RuntimeError(
            f"Business {module.NAME!r} declares MCP server {module.MCP_SERVER!r} "
            f"but {env_var} is not configured."
        )
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise RuntimeError(
            f"Business {module.NAME!r} MCP url {url!r} (from {env_var}) is not an "
            f"absolute http(s) URL."
        )
