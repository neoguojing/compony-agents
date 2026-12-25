"""Supervisor tools for submitting and checking durable background tasks."""

import uuid
from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, StructuredTool, ToolException

from compony_agents.platform.registry import ModuleManifest
from compony_agents.platform.tasks.store import PostgresTaskStore


def _owner_id(config: RunnableConfig | None) -> str:
    configurable = (config or {}).get("configurable", {})
    owner_id = configurable.get("user_id") or configurable.get("thread_id")
    if not isinstance(owner_id, str) or not owner_id:
        raise ToolException("A user_id or thread_id is required to manage background tasks.")
    return owner_id


def create_task_tools(
    task_store: PostgresTaskStore,
    modules: list[ModuleManifest],
    *,
    max_attempts: int = 3,
) -> list[BaseTool]:
    module_workflows = {module.id: set(module.background_workflows) for module in modules}

    def submit_background_task(
        module_id: str,
        workflow_id: str,
        payload: dict[str, Any],
        config: RunnableConfig,
    ) -> dict[str, str]:
        """Queue a long-running workflow and return its task id immediately."""
        workflows = module_workflows.get(module_id)
        if workflows is None or workflow_id not in workflows:
            raise ToolException(
                f"Workflow {workflow_id!r} is not enabled for module {module_id!r}. "
                "Tell the user that this task cannot be queued; do not retry."
            )
        try:
            task = task_store.submit(
                module_id=module_id,
                workflow_id=workflow_id,
                owner_id=_owner_id(config),
                payload=payload,
                max_attempts=max_attempts,
            )
        except Exception as error:
            raise ToolException(
                f"Background task submit failed: {type(error).__name__}: {error}"
            ) from error
        return {"task_id": task.id, "status": task.status}

    def get_background_task(task_id: str, config: RunnableConfig) -> dict[str, Any]:
        """Read a background task owned by this user or conversation."""
        try:
            uuid.UUID(task_id)
        except ValueError:
            raise ToolException(
                f"Invalid task id {task_id!r}. Only report ids returned by "
                "submit_background_task; never invent them."
            ) from None
        try:
            task = task_store.get(task_id, _owner_id(config))
        except Exception as error:
            raise ToolException(
                f"Background task lookup failed: {type(error).__name__}: {error}"
            ) from error
        if task is None:
            raise ToolException(f"Background task not found: {task_id}")
        return {
            "task_id": task.id,
            "module_id": task.module_id,
            "workflow_id": task.workflow_id,
            "status": task.status,
            "result": task.result,
            "error": task.error,
            "attempt_count": task.attempt_count,
            "max_attempts": task.max_attempts,
        }

    return [
        StructuredTool.from_function(
            func=submit_background_task,
            name="submit_background_task",
            description=(
                "Start an enabled long-running workflow in the durable worker queue. "
                "Returns a task id without waiting for completion. Only module IDs and "
                "workflow IDs configured on this deployment exist; never invent them."
            ),
            handle_tool_error=True,
        ),
        StructuredTool.from_function(
            func=get_background_task,
            name="get_background_task",
            description="Check the status and result of a task submitted in this conversation.",
            handle_tool_error=True,
        ),
    ]
