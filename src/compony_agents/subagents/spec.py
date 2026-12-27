"""Business subagent declarations — what a business offers, and how it runs.

A business is carried entirely by **subagents** (docs/business-model.md A1). A business
registers its declarations either synchronously under a domain agent or asynchronously
on a carrier; it never exposes both forms. ``SubagentSpec`` is the single declaration,
so a business no longer maintains "workflows" and "assistants" as unrelated lists.

``mode`` describes how one subagent executes within its business registration mode;
every mode below is a deepagents capability rather than a platform invention:

``agent``
    A declarative deepagents ``SubAgent`` (name/description/system_prompt/tools/skills).
    Prompt-only specialists discovered from ``subagents/<name>/agent.md`` land here.
``workflow``
    A ``CompiledSubAgent``: the business compiled its own LangGraph DAG because the unit
    of work needs deterministic steps (extract → validate → guard → store). The runnable
    is the business's; the platform only mounts it and knows its id.
``dynamic``
    Deepagents **dynamic subagents**: the agent dispatches other subagents from
    interpreter code (``task({description, subagentType, responseSchema})``) with loops,
    branches and parallel batches, instead of one model-chosen ``task`` call at a time.
    Requires the interpreter middleware (``langchain-quickjs``), which the platform wires
    for a synchronous business that declares any dynamic subagent — see
    ``needs_interpreter``.

``background`` selects the business registration mode: all subagents in a business
are either synchronous (``background=False``) or asynchronous
(``background=True``). A business cannot register both forms. For asynchronous
subagents, ``backend`` picks a carrier
(:mod:`compony_agents.subagents.backends`), and the self-hosted Agent Protocol server is
only the default implementation. ``graph_id`` is always business-namespaced
(``<biz>.<graph>``), which is what lets many businesses share one carrier and one
supervisor without their assistant ids colliding.

Any extra async fields on the declaration (``launch_mode``, ``update_strategy``,
``webhook``, ``notify_parent``) are passed through to the native ``AsyncSubAgent``
spec untouched — the platform does not redefine deepagents semantics.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

ExecutionMode = Literal["agent", "workflow", "dynamic"]

_MODES: frozenset[str] = frozenset({"agent", "workflow", "dynamic"})
# Modes whose execution the platform must be able to *find a runnable for*:
# ``workflow``/``dynamic`` graphs are built by the business, ``agent`` subagents are
# declarative (built by the platform from agent.md), and background runs live on a carrier.
_GRAPH_MODES: frozenset[str] = frozenset({"workflow", "dynamic"})
# Native deepagents AsyncSubAgent optional fields, forwarded verbatim.
ASYNC_PASSTHROUGH: tuple[str, ...] = (
    "mode",
    "update_strategy",
    "webhook",
    "notify_parent",
)


@dataclass(frozen=True)
class SubagentSpec:
    """One capability a business exposes to the supervisor in its selected mode.

    ``name`` is the subagent name delegated to inside the business's domain agent in
    sync mode and must be unique within the business. ``graph_id`` (default
    ``<biz>.<name>``) is the workflow / assistant id; ``async_name`` (default
    ``<biz>-async-<name>``) is what the supervisor sees in async mode.
    ``background`` is business-wide: false registers synchronously; true registers
    the business as async-only. ``async_*`` fields map onto native ``AsyncSubAgent``.
    """

    name: str
    description: str
    mode: ExecutionMode = "workflow"
    background: bool = False
    graph_id: str | None = None
    async_name: str | None = None
    async_description: str | None = None
    #: carrier name for the background variant; ``None`` = the business default
    backend: str | None = None
    #: native AsyncSubAgent fields (see ASYNC_PASSTHROUGH)
    launch_mode: Literal["isolated", "fork"] | None = None
    update_strategy: Literal["interrupt", "enqueue"] | None = None
    webhook: str | None = None
    notify_parent: bool | None = None

    def async_fields(self) -> dict[str, Any]:
        """Native async spec overrides, empty when the declaration stays at defaults."""
        values = {
            "mode": self.launch_mode,
            "update_strategy": self.update_strategy,
            "webhook": self.webhook,
            "notify_parent": self.notify_parent,
        }
        return {key: value for key, value in values.items() if value is not None}


def graph_id_for(business_id: str, spec: SubagentSpec) -> str:
    """Namespaced graph/assistant id for one spec (``<biz>.<graph>``)."""
    return spec.graph_id or f"{business_id}.{spec.name}"


def async_name_for(business_id: str, spec: SubagentSpec) -> str:
    """Supervisor-visible name of the background variant."""
    return spec.async_name or f"{business_id}-async-{spec.name}"


def needs_interpreter(specs: list[SubagentSpec]) -> bool:
    """Whether a synchronous domain agent must enable dynamic subagents."""
    return any(spec.mode == "dynamic" for spec in specs)


def validate_specs(business_id: str, specs: list[SubagentSpec]) -> None:
    """Structural validation of a business's declaration (no model, no I/O).

    Names and graph ids must be unique and namespaced: once many businesses merge into
    one supervisor and one carrier registry, a duplicate or unnamespaced id is the
    failure that surfaces far away from its cause (``Unknown assistant``, or a silent
    delegation to the wrong business).
    """
    background_modes = {item.background for item in specs}
    if len(background_modes) > 1:
        raise ValueError(
            f"Business {business_id!r} mixes synchronous and asynchronous subagents; "
            "all subagents in a business must use the same registration mode."
        )

    seen_names: set[str] = set()
    seen_graph_ids: set[str] = set()
    seen_async_names: set[str] = set()
    for spec in specs:
        where = f"Business {business_id!r} subagent"
        if not spec.name.strip():
            raise ValueError(f"{where} declares an empty name.")
        if not spec.description.strip():
            raise ValueError(f"{where} {spec.name!r} declares an empty description.")
        if spec.mode not in _MODES:
            raise ValueError(
                f"{where} {spec.name!r} has unknown mode {spec.mode!r}; expected: "
                f"{', '.join(sorted(_MODES))}."
            )
        if spec.name in seen_names:
            raise ValueError(f"{where} name {spec.name!r} is declared twice.")
        seen_names.add(spec.name)

        graph_id = graph_id_for(business_id, spec)
        prefix = f"{business_id}."
        if not graph_id.startswith(prefix):
            raise ValueError(
                f"{where} {spec.name!r} graph_id {graph_id!r} must be namespaced "
                f"as '{prefix}<workflow>'."
            )
        if graph_id in seen_graph_ids:
            raise ValueError(f"{where} graph_id {graph_id!r} is declared twice.")
        seen_graph_ids.add(graph_id)

        if spec.background:
            async_name = async_name_for(business_id, spec)
            if async_name in seen_async_names:
                raise ValueError(f"{where} async name {async_name!r} is declared twice.")
            seen_async_names.add(async_name)


def workflow_map(business_id: str, specs: list[SubagentSpec]) -> dict[str, str]:
    """``graph_id -> subagent name`` for synchronous compiled subagents."""
    return {
        graph_id_for(business_id, item): item.name
        for item in specs
        if item.mode in _GRAPH_MODES and not item.background
    }


def async_assistants(business_id: str, specs: list[SubagentSpec]) -> list[dict[str, Any]]:
    """Background declarations consumed by :mod:`subagents.backends` to build specs.

    ``backend`` names the *carrier*, never the subagent's logic; when omitted the
    business-level backend default applies in :mod:`subagents.backends`.
    """
    assistants: list[dict[str, Any]] = []
    for spec in specs:
        if not spec.background:
            continue
        assistant: dict[str, Any] = {
            "name": async_name_for(business_id, spec),
            "description": spec.async_description or spec.description,
            "graph_id": graph_id_for(business_id, spec),
        }
        if spec.backend:
            assistant["backend"] = spec.backend
        assistant.update(spec.async_fields())
        assistants.append(assistant)
    return assistants


def graph_subagent_names(business_id: str, specs: list[SubagentSpec]) -> set[str]:
    """Names the business must produce as synchronous compiled subagents."""
    return {item.name for item in specs if item.mode in _GRAPH_MODES and not item.background}


def background_graph_ids(business_id: str, specs: list[SubagentSpec]) -> set[str]:
    """Graph ids a carrier must serve for this business."""
    return {graph_id_for(business_id, s) for s in specs if s.background}


def describe(business_id: str, specs: list[SubagentSpec]) -> list[dict[str, Any]]:
    """Machine-readable form for the ``/agents`` topology endpoint."""
    return [
        {
            "name": spec.name,
            "description": spec.description,
            "mode": spec.mode,
            "background": spec.background,
            "graph_id": graph_id_for(business_id, spec),
            "async_name": async_name_for(business_id, spec) if spec.background else None,
            "backend": spec.backend,
        }
        for spec in specs
    ]


def is_async_registration(business_id: str, specs: list[SubagentSpec]) -> bool:
    """Whether a business's subagents all register asynchronously."""
    modes = {item.background for item in specs}
    if len(modes) > 1:
        raise ValueError(
            f"Business {business_id!r} mixes synchronous and asynchronous subagents; "
            "all subagents in a business must use the same registration mode."
        )
    return modes == {True}
