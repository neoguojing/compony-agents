"""Object-oriented contract for a business module.

A business is a self-contained class: it declares who it is (``name``,
``description``), what capabilities it exposes (``subagents``), what tools/MCP
surface it owns, and how those capabilities are built and executed. The platform
consumes business *instances*, never module-level globals, so adding a business
means subclassing :class:`Business` and registering one instance.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, ClassVar

from deepagents import AsyncSubAgent, CompiledSubAgent
from langchain_core.language_models import BaseChatModel
from langgraph.types import Checkpointer

from compony_agents.agents.mcp import load_mcp_tools_sync
from compony_agents.agents.memory import create_memory_tools
from compony_agents.subagents import spec
from compony_agents.subagents.backends import DEFAULT_BACKEND, build_async_subagents
from compony_agents.subagents.spec import SubagentSpec

TaskHandler = Callable[[dict[str, Any], str], Awaitable[Any]]


class Business:
    """Base class for one self-contained business capability surface."""

    name: ClassVar[str]
    description: ClassVar[str] = ""
    subagents: ClassVar[Sequence[SubagentSpec]] = ()
    memory_enabled: ClassVar[bool] = False
    mcp_server: ClassVar[str] = ""
    mcp_tools: ClassVar[Sequence[str]] = ()
    async_backend: ClassVar[str] = DEFAULT_BACKEND

    @property
    def subagent_specs(self) -> list[SubagentSpec]:
        """The business's declared subagents as a list."""
        return list(self.subagents)

    @property
    def is_async(self) -> bool:
        """Whether this business registers its capabilities asynchronously."""
        return spec.is_async_registration(self.name, self.subagent_specs)

    @property
    def workflow_map(self) -> dict[str, str]:
        """Derived ``graph_id -> subagent name`` map for synchronous graphs."""
        return spec.workflow_map(self.name, self.subagent_specs)

    @property
    def async_assistants(self) -> list[dict[str, Any]]:
        """Derived background declarations consumed by the carrier backend."""
        return spec.async_assistants(self.name, self.subagent_specs)

    def validate(self) -> None:
        """Validate the declared subagent surface (names, ids, registration mode)."""
        spec.validate_specs(self.name, self.subagent_specs)

    def validate_sync_graphs(self, built_names: set[str]) -> None:
        """Assert built synchronous graphs match the declaration exactly."""
        if not self.name or not self.subagent_specs:
            return
        self._assert_declaration_matches(
            built_names,
            spec.graph_subagent_names(self.name, self.subagent_specs),
            kind="workflow/dynamic subagent",
            source="workflow_subagents()",
        )

    def validate_task_handlers(self, handlers: Mapping[str, object]) -> None:
        """Assert provided handlers match the declared background graph ids exactly."""
        if not self.name or not self.subagent_specs:
            return
        self._assert_declaration_matches(
            set(handlers),
            spec.background_graph_ids(self.name, self.subagent_specs),
            kind="background",
            source="task_handlers()",
        )

    def _assert_declaration_matches(
        self,
        actual: set[str],
        declared: set[str],
        *,
        kind: str,
        source: str,
    ) -> None:
        missing = declared - actual
        extra = actual - declared
        if not (missing or extra):
            return
        details = []
        if missing:
            details.append(f"declared but not provided: {', '.join(sorted(missing))}")
        if extra:
            details.append(f"provided but not declared: {', '.join(sorted(extra))}")
        raise RuntimeError(
            f"Business {self.name!r} {kind} mismatch ({'; '.join(details)}). "
            f"{source} must produce exactly what subagents declares."
        )

    def mcp_connection(self, settings: Any) -> dict[str, Any] | None:
        """MCP connection declaration; ``None`` when the business owns no MCP server."""
        return None

    def tools(self, settings: Any) -> list[Any]:
        """Tools owned by the business's synchronous domain agent."""
        declared: list[Any] = []
        if self.memory_enabled:
            declared.extend(create_memory_tools(self.name))
        if self.mcp_server:
            declared.extend(
                load_mcp_tools_sync(
                    self.mcp_connection(settings) or {},
                    list(self.mcp_tools),
                )
            )
        return declared

    def workflow_subagents(
        self,
        model: BaseChatModel,
        *,
        checkpointer: Checkpointer | None = None,
    ) -> list[CompiledSubAgent]:
        """Compiled synchronous subagents; async-only businesses build none."""
        return []

    def task_handlers(
        self,
        model: BaseChatModel,
        checkpointer: Checkpointer | None,
    ) -> dict[str, TaskHandler]:
        """Background graph handlers served by a carrier; sync-only businesses serve none."""
        return {}

    def async_subagents(self, settings: Any) -> list[AsyncSubAgent]:
        """Native ``AsyncSubAgent`` specs resolved through the configured carrier."""
        return build_async_subagents(self, settings)  # type: ignore[return-value]

    def build_mcp_server(self) -> Any:
        """Build this business's standalone FastMCP server."""
        raise NotImplementedError(f"Business {self.name!r} does not provide an MCP server.")
