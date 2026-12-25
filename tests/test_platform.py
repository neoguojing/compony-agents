import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from compony_agents.agents.dynamic import create_send_fanout_subagent
from compony_agents.agents.memory import create_memory_tools
from compony_agents.platform.registry import WORKFLOW_MODULES, ModuleManifest, discover_modules
from compony_agents.platform.tasks.tools import create_task_tools
from compony_agents.settings import Settings
from compony_agents.workers.async_tasks import AsyncTaskWorker, _create_workflow_handlers


def test_settings_use_separate_persistence_databases_by_default() -> None:
    settings = Settings(_env_file=None)

    assert settings.database_url.startswith("postgresql://")
    assert settings.database_url.rsplit("/", 1)[-1] == "agent_platform"
    assert settings.resume_database_url.rsplit("/", 1)[-1] == "resumes"
    assert settings.database_url != settings.resume_database_url


def test_module_registry_rejects_unregistered_workflows(tmp_path: Path) -> None:
    module_dir = tmp_path / "resume"
    module_dir.mkdir()
    (module_dir / "module.toml").write_text(
        """
id = "resume"
version = "1.0"
description = "Resume module"
workflows = ["resume.unknown"]
""",
        encoding="utf-8",
    )

    with pytest.raises(LookupError, match="has no registered domain workflow subagent"):
        discover_modules(tmp_path)


def test_module_registry_allows_sync_workflow_without_background_worker(
    tmp_path: Path,
) -> None:
    module_dir = tmp_path / "resume"
    module_dir.mkdir()
    (module_dir / "module.toml").write_text(
        """
id = "resume"
version = "1.0"
description = "Resume module"
workflows = ["resume.pdf_parse"]
""",
        encoding="utf-8",
    )

    [module] = discover_modules(tmp_path)

    assert module.workflows == ["resume.pdf_parse"]
    assert module.background_workflows == []


@pytest.mark.asyncio
async def test_send_fanout_subagent_bounds_concurrency_and_reports_item_failures() -> None:
    active = 0
    max_active = 0
    lock = asyncio.Lock()

    async def process(item: str) -> str:
        nonlocal active, max_active
        async with lock:
            active += 1
            max_active = max(max_active, active)
        try:
            await asyncio.sleep(0.01)
            if item == "bad":
                raise ValueError("invalid input")
            return item.upper()
        finally:
            async with lock:
                active -= 1

    subagent = create_send_fanout_subagent(
        name="batch",
        description="batch test",
        processor=process,
        max_concurrency=2,
    )
    result = await subagent["runnable"].ainvoke(
        {"messages": [{"role": "user", "content": json.dumps(["one", "bad", "two"])}]}
    )
    output = json.loads(result["messages"][0].content)

    assert max_active == 2
    assert {item["item"]: item["status"] for item in output} == {
        "one": "succeeded",
        "bad": "failed",
        "two": "succeeded",
    }


@pytest.mark.asyncio
async def test_send_fanout_subagent_rejects_batches_over_limit() -> None:
    subagent = create_send_fanout_subagent(
        name="batch",
        description="batch test",
        processor=lambda item: item,
        max_items=1,
    )

    with pytest.raises(ValueError, match="maximum of 1 items"):
        await subagent["runnable"].ainvoke(
            {"messages": [{"role": "user", "content": '["one", "two"]'}]}
        )


def test_memory_and_task_tools_hide_runtime_from_model_schema() -> None:
    module = ModuleManifest(
        id="resume",
        version="1.0",
        description="Resume module",
        background_workflows=["resume.pdf_parse"],
    )
    tools = [*create_memory_tools("resume"), *create_task_tools(None, [module])]  # type: ignore[arg-type]

    for tool in tools:
        assert "runtime" not in tool.tool_call_schema.model_fields


def test_worker_registers_each_allowlisted_workflow(monkeypatch: pytest.MonkeyPatch) -> None:
    class Model:
        def with_structured_output(self, _schema: dict[str, Any]) -> Any:
            return self

    monkeypatch.setattr(
        "compony_agents.domains.resume.tasks.get_settings",
        lambda: SimpleNamespace(resume_file_dir=None),
    )

    handlers = _create_workflow_handlers(Model(), None)  # type: ignore[arg-type]

    assert set(handlers) == set(WORKFLOW_MODULES)


class _FakeTaskStore:
    def __init__(self, task: Any) -> None:
        self.task = task
        self.events: list[tuple[str, Any]] = []

    def claim(self, _worker_id: str, _lease_seconds: int) -> Any:
        task, self.task = self.task, None
        return task

    def heartbeat(self, *_args: Any) -> None:
        self.events.append(("heartbeat", None))

    def complete(self, _task_id: str, _worker_id: str, result: Any) -> None:
        self.events.append(("complete", result))

    def fail(self, _task_id: str, _worker_id: str, error: str) -> None:
        self.events.append(("fail", error))


def _task(workflow_id: str = "resume.pdf_parse") -> SimpleNamespace:
    return SimpleNamespace(
        id="task-1",
        module_id="resume",
        workflow_id=workflow_id,
        payload={"file_path": "/resumes/candidate.pdf"},
    )


@pytest.mark.asyncio
async def test_worker_completes_task_and_records_handler_failures() -> None:
    task_store = _FakeTaskStore(_task())
    worker = AsyncTaskWorker(
        task_store,  # type: ignore[arg-type]
        {"resume.pdf_parse": lambda _payload, _task_id: asyncio.sleep(0, result={"saved": True})},
    )

    assert await worker.run_once()
    assert task_store.events == [("complete", {"saved": True})]

    failing_store = _FakeTaskStore(_task())

    async def fail_handler(_payload: dict[str, Any], _task_id: str) -> None:
        raise RuntimeError("parse failed")

    worker = AsyncTaskWorker(
        failing_store,  # type: ignore[arg-type]
        {"resume.pdf_parse": fail_handler},
    )

    assert await worker.run_once()
    assert failing_store.events == [("fail", "RuntimeError: parse failed")]
