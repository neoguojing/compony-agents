"""Supervisor tools for submitting and checking durable background tasks."""

from typing import Any

from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool, StructuredTool

from compony_agents.platform.registry import ModuleManifest
from compony_agents.platform.tasks.store import PostgresTaskStore


def _owner_id(runtime: ToolRuntime) -> str:
    configurable = runtime.config.get("configurable", {})
    owner_id = configurable.get("user_id") or configurable.get("thread_id")
    if not isinstance(owner_id, str) or not owner_id:
        raise ValueError("A user_id or thread_id is required to manage background tasks.")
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
        runtime: ToolRuntime,
    ) -> dict[str, str]:
        """Queue a long-running workflow and return its task id immediately."""
        workflows = module_workflows.get(module_id)
        if workflows is None or workflow_id not in workflows:
            raise ValueError(f"Workflow {workflow_id!r} is not enabled for module {module_id!r}.")
        task = task_store.submit(
            module_id=module_id,
            workflow_id=workflow_id,
            owner_id=_owner_id(runtime),
            payload=payload,
            max_attempts=max_attempts,
        )
        return {"task_id": task.id, "status": task.status}

    def get_background_task(task_id: str, runtime: ToolRuntime) -> dict[str, Any]:
        """Read a background task owned by this user or conversation."""
        task = task_store.get(task_id, _owner_id(runtime))
        if task is None:
            raise LookupError(f"Background task not found: {task_id}")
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
                "Returns a task id without waiting for completion."
            ),
        ),
        StructuredTool.from_function(
            func=get_background_task,
            name="get_background_task",
            description="Check the status and result of a task submitted in this conversation.",
        ),
    ]
