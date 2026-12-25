"""Explicit runtime factories for domain-specific workflow subagents."""

from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from deepagents import CompiledSubAgent
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool
from langgraph.types import Checkpointer

from compony_agents.domains.resume.agent import create_resume_subagents
from compony_agents.domains.resume.tasks import create_resume_task_handlers
from compony_agents.platform.registry import WORKFLOW_SUBAGENTS, ModuleManifest

WorkflowSubagentFactory = Callable[..., list[CompiledSubAgent]]
TaskHandler = Callable[[dict[str, Any], str], Awaitable[Any]]
DomainTool = BaseTool | Callable[..., Any] | dict[str, Any]
DomainToolFactory = Callable[[ModuleManifest], Sequence[DomainTool]]
WorkflowHandlerFactory = Callable[
    [BaseChatModel, Checkpointer | None],
    dict[str, TaskHandler],
]

DOMAIN_TOOL_FACTORIES: dict[str, DomainToolFactory] = {}
DOMAIN_WORKFLOW_SUBAGENT_FACTORIES: dict[str, WorkflowSubagentFactory] = {
    "resume": create_resume_subagents,
}
DOMAIN_WORKFLOW_HANDLER_FACTORIES: dict[str, WorkflowHandlerFactory] = {
    "resume": create_resume_task_handlers,
}


def create_module_tools(module: ModuleManifest) -> list[DomainTool]:
    """Create the explicitly registered Python tools owned by a module."""
    factory = DOMAIN_TOOL_FACTORIES.get(module.id)
    return list(factory(module)) if factory is not None else []


def create_module_workflow_subagents(
    module_id: str,
    workflow_ids: Sequence[str],
    *,
    model: BaseChatModel,
    checkpointer: Checkpointer | None = None,
) -> list[CompiledSubAgent]:
    """Build only the configured workflow subagents for a module."""
    factory = DOMAIN_WORKFLOW_SUBAGENT_FACTORIES.get(module_id)
    if factory is None:
        raise LookupError(f"No workflow subagent factory is registered for module {module_id!r}.")

    expected_names: list[str] = []
    for workflow_id in workflow_ids:
        subagent_name = WORKFLOW_SUBAGENTS.get(workflow_id)
        if subagent_name is None:
            raise LookupError(f"No workflow subagent is registered for {workflow_id!r}.")
        if subagent_name not in expected_names:
            expected_names.append(subagent_name)

    created = factory(
        model=model,
        checkpointer=checkpointer,
    )
    subagents_by_name = {subagent["name"]: subagent for subagent in created}
    missing_names = set(expected_names) - subagents_by_name.keys()
    if missing_names:
        raise LookupError(
            f"Workflow factory for module {module_id!r} did not create subagent(s): "
            f"{', '.join(sorted(missing_names))}"
        )
    return [subagents_by_name[name] for name in expected_names]


def create_domain_workflow_handlers(
    model: BaseChatModel,
    checkpointer: Checkpointer | None = None,
) -> dict[str, TaskHandler]:
    """Create the allowlisted background workflow handlers supplied by domains."""
    handlers: dict[str, TaskHandler] = {}
    for _module_id, factory in DOMAIN_WORKFLOW_HANDLER_FACTORIES.items():
        for workflow_id, handler in factory(model, checkpointer).items():
            if workflow_id in handlers:
                raise ValueError(f"Duplicate background workflow handler: {workflow_id!r}.")
            handlers[workflow_id] = handler
    return handlers
