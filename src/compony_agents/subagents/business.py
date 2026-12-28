"""Object-oriented contract for a business module.

A business constructs its capabilities into deepagents subagent arrays using the
native deepagents typed dictionaries unchanged:

* :attr:`Business.subagents` — ``SubAgent`` fields: ``name``, ``description``,
  ``system_prompt``, ``mode`` (``"isolated" | "fork"``), ``tools``, ``model``,
  ``middleware``, ``interrupt_on``, ``skills``, ``response_format``,
  ``permissions``; or ``CompiledSubAgent`` fields: ``name``, ``description``,
  ``runnable``, ``mode``. Override :meth:`create_subagents` when compiled graphs
  need ``model`` / ``checkpointer`` at assembly time.
* :attr:`Business.async_subagents` — ``AsyncSubAgent`` fields: ``name``,
  ``description``, ``graph_id``, ``url``, ``headers``, ``mode``,
  ``update_strategy``, ``webhook``, ``notify_parent``. Returned unchanged by
  :meth:`create_async_subagents`; platform assembly resolves protocol transport.

The platform consumes business *instances*, never module-level globals, so adding
a business means subclassing :class:`Business` and registering one instance.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, ClassVar, Literal

from deepagents import AsyncSubAgent, CompiledSubAgent, SubAgent
from langchain_core.language_models import BaseChatModel
from langgraph.types import Checkpointer

if TYPE_CHECKING:
    from deepagents.middleware.filesystem import FilesystemPermission
    from langchain.agents.middleware import InterruptOnConfig
    from langchain.agents.middleware.types import AgentMiddleware
    from langchain.agents.structured_output import ResponseFormat
    from langchain_core.runnables import Runnable
    from langchain_core.tools import BaseTool

_SYNC_PARAM_FIELDS = (
    "system_prompt",
    "tools",
    "model",
    "middleware",
    "interrupt_on",
    "skills",
    "response_format",
    "permissions",
)


class Business:
    """Base class for one self-contained business capability surface.

    Subagent parameters are class attributes; subclasses override them and combine
    different subagents via :meth:`subagent` / :meth:`compiled_subagent` /
    :meth:`async_subagent` (or override ``create_subagents`` /
    ``create_async_subagents`` directly).
    """

    name: ClassVar[str]
    description: ClassVar[str] = ""

    # Native SubAgent parameters (shared defaults for subclasses).
    system_prompt: ClassVar[str | None] = None
    mode: ClassVar[Literal["isolated", "fork"]] = "isolated"
    tools: ClassVar[Sequence[BaseTool | Callable | dict[str, Any]] | None] = None
    model: ClassVar[str | BaseChatModel | None] = None
    middleware: ClassVar[list[AgentMiddleware] | None] = None
    interrupt_on: ClassVar[dict[str, bool | InterruptOnConfig] | None] = None
    skills: ClassVar[list[str] | None] = None
    response_format: ClassVar[ResponseFormat[Any] | type | dict[str, Any] | None] = None
    permissions: ClassVar[list[FilesystemPermission] | None] = None

    # Native CompiledSubAgent parameter.
    runnable: ClassVar[Runnable | None] = None

    # Native AsyncSubAgent parameters.
    graph_id: ClassVar[str | None] = None
    url: ClassVar[str | None] = None
    headers: ClassVar[dict[str, str] | None] = None
    update_strategy: ClassVar[Literal["interrupt", "enqueue"] | None] = None
    webhook: ClassVar[str | None] = None
    notify_parent: ClassVar[bool | None] = None

    # Explicit multi-subagent arrays (alternative to single-subagent attributes).
    subagents: ClassVar[Sequence[SubAgent | CompiledSubAgent]] = ()
    async_subagents: ClassVar[Sequence[AsyncSubAgent]] = ()

    def subagent(self, **overrides: Any) -> SubAgent:
        """Build one native ``SubAgent`` dict from the business attributes."""
        values: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "system_prompt": self.system_prompt,
            "mode": self.mode,
            "tools": self.tools,
            "model": self.model,
            "middleware": self.middleware,
            "interrupt_on": self.interrupt_on,
            "skills": self.skills,
            "response_format": self.response_format,
            "permissions": self.permissions,
        }
        values.update(overrides)
        return {key: value for key, value in values.items() if value is not None}

    def compiled_subagent(self, **overrides: Any) -> CompiledSubAgent:
        """Build one native ``CompiledSubAgent`` dict from the business attributes."""
        values: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "runnable": self.runnable,
            "mode": self.mode,
        }
        values.update(overrides)
        spec = {key: value for key, value in values.items() if value is not None}
        if spec.get("runnable") is None:
            raise ValueError(f"Business {self.name!r} compiled subagent requires a runnable.")
        return spec  # type: ignore[return-value]

    def async_subagent(self, **overrides: Any) -> AsyncSubAgent:
        """Build one native ``AsyncSubAgent`` dict from the business attributes."""
        values: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "graph_id": self.graph_id,
            "url": self.url,
            "headers": self.headers,
            "mode": self.mode,
            "update_strategy": self.update_strategy,
            "webhook": self.webhook,
            "notify_parent": self.notify_parent,
        }
        values.update(overrides)
        spec = {key: value for key, value in values.items() if value is not None}
        if "headers" in spec:
            spec["headers"] = dict(spec["headers"])
        if not spec.get("graph_id"):
            raise ValueError(f"Business {self.name!r} async subagent requires a graph_id.")
        return spec  # type: ignore[return-value]

    def subagent_configs(self) -> list[SubAgent | CompiledSubAgent]:
        """Resolve synchronous subagents from arrays or single-subagent attributes."""
        if self.subagents:
            return list(self.subagents)
        if self.runnable is not None:
            return [self.compiled_subagent()]
        if any(getattr(self, field) is not None for field in _SYNC_PARAM_FIELDS) or (
            self.mode != "isolated"
        ):
            return [self.subagent()]
        return []

    def async_subagent_configs(self) -> list[AsyncSubAgent]:
        """Resolve async subagents from the array or single-subagent attributes."""
        if self.async_subagents:
            return list(self.async_subagents)
        if self.graph_id is not None:
            return [self.async_subagent()]
        return []

    @property
    def is_async(self) -> bool:
        """Whether this business registers asynchronously."""
        return bool(self.async_subagent_configs())

    def validate(self) -> None:
        """Validate the business's subagent arrays."""
        sync_subagents = self.subagent_configs()
        async_subagents = self.async_subagent_configs()
        if sync_subagents and async_subagents:
            raise ValueError(
                f"Business {self.name!r} mixes synchronous and asynchronous subagents; "
                "all subagents in a business must use the same registration mode."
            )
        names = [entry["name"] for entry in (*sync_subagents, *async_subagents)]
        if len(names) != len(set(names)):
            raise ValueError(f"Business {self.name!r} declares duplicate subagent names.")
        seen_graph_ids: set[str] = set()
        for entry in async_subagents:
            graph_id = entry["graph_id"]
            prefix = f"{self.name}."
            if not graph_id.startswith(prefix):
                raise ValueError(
                    f"Business {self.name!r} subagent {entry['name']!r} graph_id {graph_id!r} "
                    f"must be namespaced as '{prefix}<workflow>'."
                )
            if graph_id in seen_graph_ids:
                raise ValueError(
                    f"Business {self.name!r} async subagent graph_id {graph_id!r} "
                    "is declared twice."
                )
            seen_graph_ids.add(graph_id)

    def create_subagents(
        self,
        model: BaseChatModel,
        *,
        checkpointer: Checkpointer | None = None,
    ) -> list[SubAgent | CompiledSubAgent]:
        """Create this business's synchronous subagents for the supervisor."""
        return self.subagent_configs()

    def create_async_subagents(self) -> list[AsyncSubAgent]:
        """Return this business's declared native ``AsyncSubAgent`` specs."""
        return self.async_subagent_configs()
