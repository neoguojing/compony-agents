"""Worker loop for durable PostgreSQL-backed LangGraph workflows."""

import asyncio
import os
import socket
from collections.abc import Awaitable, Callable
from typing import Any

from langchain_openai import ChatOpenAI

from compony_agents.domains.registry import create_domain_workflow_handlers
from compony_agents.platform.persistence import get_postgres_resources
from compony_agents.platform.registry import WORKFLOW_MODULES
from compony_agents.platform.tasks.store import AgentTask, PostgresTaskStore
from compony_agents.settings import get_settings

TaskHandler = Callable[[dict[str, Any], str], Awaitable[Any]]


class AsyncTaskWorker:
    """Claim tasks with PostgreSQL leases and retry failed workflow runs."""

    def __init__(
        self,
        task_store: PostgresTaskStore,
        handlers: dict[str, TaskHandler],
        *,
        poll_seconds: float = 1.0,
        lease_seconds: int = 120,
        worker_id: str | None = None,
    ):
        if poll_seconds <= 0 or lease_seconds < 3:
            raise ValueError("Polling must be positive and task leases must be at least 3s.")
        self.task_store = task_store
        self.handlers = handlers
        self.poll_seconds = poll_seconds
        self.lease_seconds = lease_seconds
        self.worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}"

    async def run_once(self) -> bool:
        task = self.task_store.claim(self.worker_id, self.lease_seconds)
        if task is None:
            return False
        await self._execute(task)
        return True

    async def run_forever(self, stop_event: asyncio.Event | None = None) -> None:
        stop = stop_event or asyncio.Event()
        while not stop.is_set():
            if await self.run_once():
                continue
            try:
                await asyncio.wait_for(stop.wait(), timeout=self.poll_seconds)
            except TimeoutError:
                pass

    async def _execute(self, task: AgentTask) -> None:
        handler = self.handlers.get(task.workflow_id)
        if handler is None:
            self.task_store.fail(
                task.id,
                self.worker_id,
                f"No worker handler is registered for {task.workflow_id!r}.",
            )
            return

        run = asyncio.create_task(handler(task.payload, task.id))
        try:
            while not run.done():
                done, _ = await asyncio.wait(
                    {run},
                    timeout=max(1, self.lease_seconds // 3),
                )
                if not done:
                    self.task_store.heartbeat(task.id, self.worker_id)
            result = run.result()
            self.task_store.complete(task.id, self.worker_id, result)
        except asyncio.CancelledError:
            run.cancel()
            raise
        except Exception as error:
            self.task_store.fail(
                task.id,
                self.worker_id,
                f"{type(error).__name__}: {error}",
            )


def _create_workflow_handlers(
    model: ChatOpenAI,
    checkpointer: Any,
) -> dict[str, TaskHandler]:
    handlers = create_domain_workflow_handlers(model, checkpointer)
    if set(handlers) != set(WORKFLOW_MODULES):
        raise RuntimeError("The workflow registry and worker handlers are out of sync.")
    return handlers


async def main() -> None:
    settings = get_settings()
    if not settings.database_url:
        raise RuntimeError(
            "DATABASE_URL is required to run the async task worker; "
            "an empty value disables the durable PostgreSQL task queue."
        )
    resources = get_postgres_resources(settings.database_url)
    try:
        resources.setup()
        await resources.setup_async()
        task_store = PostgresTaskStore(resources.pool)
        chat_kwargs: dict[str, object] = {}
        if getattr(settings, "model_disable_thinking", True):
            chat_kwargs["extra_body"] = {"think": False}
        model = ChatOpenAI(
            model=settings.openai_model,
            api_key=settings.litellm_master_key,
            base_url=settings.openai_base_url,
            **chat_kwargs,
        )
        worker = AsyncTaskWorker(
            task_store,
            _create_workflow_handlers(model, resources.checkpointer),
            poll_seconds=settings.async_task_poll_seconds,
            lease_seconds=settings.async_task_lease_seconds,
        )
        await worker.run_forever()
    finally:
        await resources.aclose()


if __name__ == "__main__":
    asyncio.run(main())
