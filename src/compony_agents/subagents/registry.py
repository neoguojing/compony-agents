"""Explicit business factory: the only place businesses are wired into the platform.

A business is a :class:`~compony_agents.subagents.business.Business` subclass
exposing the contract in ``docs/business-model.md``: ``name``, ``description``,
``subagents`` / ``async_subagents`` arrays, plus ``create_subagents()``,
``create_async_subagents()`` and ``validate()``. Code is the registry — nothing is
imported dynamically from configuration.

:class:`BusinessRegistry` is the factory class: it instantiates the registered
businesses, selects and validates them for a deployment, and calls each business's
``create_subagents()`` / ``create_async_subagents()`` to aggregate their subagents
for the supervisor; async protocol transport is resolved here so businesses stay
independent of any protocol server. Everything a business must get right is checked here
at assembly time, because with many businesses a wrong declaration no longer fails
near its cause: it shows up as a missing supervisor tool or an ``Unknown assistant``
far away.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from deepagents import AsyncSubAgent, CompiledSubAgent, SubAgent
from langchain_core.language_models import BaseChatModel
from langgraph.types import Checkpointer

from compony_agents.settings import Settings
from compony_agents.subagents.business import Business
from compony_agents.subagents.resume.business import ResumeBusiness


class BusinessRegistry:
    """Factory that assembles businesses and aggregates their subagents."""

    def __init__(self, business_classes: Sequence[type[Business]] = ()) -> None:
        self._businesses: dict[str, Business] = {}
        for business_class in business_classes:
            business = business_class()
            name = getattr(business, "name", "")
            if not name:
                raise ValueError(
                    f"Business class {business_class.__name__!r} declares an empty name."
                )
            if name in self._businesses:
                raise ValueError(f"Business id {name!r} is registered twice.")
            self._businesses[name] = business

    @classmethod
    def from_businesses(cls, businesses: Mapping[str, Business]) -> "BusinessRegistry":
        """Create a factory over existing instances (tests and custom deployments)."""
        registry = cls()
        registry._businesses = dict(businesses)
        return registry

    @property
    def businesses(self) -> dict[str, Business]:
        """Registered business instances keyed by business id."""
        return self._businesses

    @property
    def names(self) -> list[str]:
        """Registered business ids in deterministic order."""
        return sorted(self._businesses)

    def get(self, name: str) -> Business:
        try:
            return self._businesses[name]
        except KeyError:
            known = ", ".join(self.names) or "(none)"
            raise LookupError(f"Unknown business id(s): {name}. Registered: {known}") from None

    def _businesses_for_ids(self, requested_raw: str, *, error: type[Exception]) -> list[Business]:
        requested = {name.strip() for name in requested_raw.split(",") if name.strip()}
        if not requested or "*" in requested:
            return [self._businesses[name] for name in self.names]
        unknown = requested - self._businesses.keys()
        if unknown:
            known = ", ".join(self.names) or "(none)"
            raise error(
                f"Unknown business id(s): {', '.join(sorted(unknown))}. Registered: {known}"
            )
        return [self._businesses[name] for name in sorted(requested)]

    def enabled_businesses(self, settings: Any) -> list[Business]:
        """Select businesses via ENABLED_SUBAGENTS ('*' = all registered)."""
        return self._businesses_for_ids(
            getattr(settings, "enabled_subagents", "*"),
            error=LookupError,
        )

    def synchronous_businesses(self, businesses: Sequence[Business]) -> list[Business]:
        """Businesses whose subagents are registered synchronously."""
        return [business for business in businesses if not business.is_async]

    def asynchronous_businesses(self, businesses: Sequence[Business]) -> list[Business]:
        """Businesses registered asynchronously (background subagents)."""
        return [business for business in businesses if business.is_async]

    def aggregate_sync_subagents(
        self,
        businesses: Sequence[Business],
        model: BaseChatModel,
        *,
        checkpointer: Checkpointer | None = None,
    ) -> list[SubAgent | CompiledSubAgent]:
        """Call each business's ``create_subagents()`` and aggregate the results."""
        subagents: list[SubAgent | CompiledSubAgent] = []
        for business in businesses:
            subagents.extend(business.create_subagents(model, checkpointer=checkpointer))
        return subagents

    def aggregate_async_subagents(
        self,
        businesses: Sequence[Business],
        settings: Settings,
    ) -> list[AsyncSubAgent]:
        """Aggregate async subagents and resolve their platform protocol transport."""
        specs: list[AsyncSubAgent] = []
        for business in businesses:
            for assistant in business.create_async_subagents():
                specs.append(_resolve_async_subagent(business.name, assistant, settings))
        names = [entry["name"] for entry in specs]
        if len(names) != len(set(names)):
            duplicates = sorted({name for name in names if names.count(name) > 1})
            raise ValueError(
                f"Subagent names must be unique: {', '.join(duplicates)} declared by "
                "multiple async businesses."
            )
        return specs

    def assemble_supervisor(
        self,
        settings: Settings,
        model: BaseChatModel,
        *,
        checkpointer: Checkpointer | None = None,
    ) -> list[SubAgent | CompiledSubAgent | AsyncSubAgent]:
        """Select businesses, validate contracts and aggregate their subagents."""
        businesses = self.enabled_businesses(settings)
        for business in businesses:
            business.validate()
        subagents: list[SubAgent | CompiledSubAgent | AsyncSubAgent] = [
            *self.aggregate_sync_subagents(
                self.synchronous_businesses(businesses),
                model,
                checkpointer=checkpointer,
            ),
            *self.aggregate_async_subagents(businesses, settings),
        ]
        names = [subagent["name"] for subagent in subagents]
        if len(names) != len(set(names)):
            raise ValueError("Subagent names must be unique.")
        return subagents


_ASYNC_PASSTHROUGH: tuple[str, ...] = (
    "mode",
    "update_strategy",
    "notify_parent",
)


def _resolve_async_subagent(
    business_id: str,
    assistant: AsyncSubAgent,
    settings: Settings,
) -> AsyncSubAgent:
    """Attach Agent Protocol transport to a declared native AsyncSubAgent spec.

    The business only declares its native subagent; deployment details (server URL
    and bearer auth) are injected here at supervisor assembly time. Explicit
    ``url`` / ``headers`` on the declaration win (``url=""`` forces in-process ASGI
    by omitting ``url``), and unknown keys are not forwarded.
    """
    spec: dict[str, Any] = {
        "name": assistant["name"],
        "description": assistant["description"],
        "graph_id": assistant["graph_id"],
    }
    for key in _ASYNC_PASSTHROUGH:
        if key in assistant:
            spec[key] = assistant[key]

    declared_url = assistant.get("url")
    url = declared_url if declared_url is not None else settings.business_protocol_url(business_id)
    if url:
        spec["url"] = url

    # A declared webhook (including an explicit "" placeholder) opts the subagent
    # into completion callbacks; an empty declaration resolves to the configured
    # per-business/global callback URL.
    if "webhook" in assistant:
        declared_webhook = assistant.get("webhook")
        webhook = (
            declared_webhook if declared_webhook else settings.business_webhook_url(business_id)
        )
        if webhook:
            spec["webhook"] = webhook

    headers: dict[str, str] = {}
    if settings.protocol_api_key:
        headers["Authorization"] = f"Bearer {settings.protocol_api_key}"
    headers.update(assistant.get("headers") or {})
    if headers:
        spec["headers"] = headers
    return spec  # type: ignore[return-value]


BUSINESS_CLASSES: tuple[type[Business], ...] = (ResumeBusiness,)
BUSINESS_REGISTRY = BusinessRegistry(BUSINESS_CLASSES)


def get_registry() -> BusinessRegistry:
    """Return the active business factory."""
    return BUSINESS_REGISTRY
