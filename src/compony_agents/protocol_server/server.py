"""Minimal self-hosted Agent Protocol server (FastAPI).

Implements exactly the endpoints the LangGraph SDK drives from
``AsyncSubAgentMiddleware``:

    GET  /ok
    POST /threads
    POST /threads/{thread_id}/runs
    GET  /threads/{thread_id}/runs/{run_id}
    GET  /threads/{thread_id}
    POST /threads/{thread_id}/runs/{run_id}/cancel

Business dispatch: each run carries ``assistant_id`` (namespaced
``<biz>.<workflow>``); the registry maps it to a graph handler
``async (payload, thread_id) -> result``. One instance serves the businesses
selected by ``PROTOCOL_BUSINESSES`` (async business ids or ``*``) — isolated per
business or multi-tenant — and its handlers serve async-only registrations.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from types import ModuleType
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request

from compony_agents.protocol_server.store import ProtocolStore
from compony_agents.subagents import spec as subagent_spec

RunHandler = Callable[[dict[str, Any], str], Awaitable[Any]]
# run_id -> executor task, enabling true cancellation (upstream example only
# flips the stored status while the coroutine keeps running).
_RUN_TASKS: dict[str, asyncio.Task[Any]] = {}


def extract_user_payload(body: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """Return (user_text, graph payload) from an Agent Protocol run body.

    A JSON-object message becomes the payload directly; plain text is treated
    as a single ``file_path`` (the dominant input shape of the resume graphs).
    """
    messages = (body.get("input") or {}).get("messages") or []
    user_text = next(
        (m.get("content", "") for m in reversed(messages) if m.get("role") == "user"),
        "",
    )
    if isinstance(user_text, list):  # content-part arrays (multimodal shapes)
        user_text = "".join(p.get("text", "") for p in user_text if isinstance(p, dict))
    text = (user_text or "").strip()
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict):
            return text, parsed
    return text, {"file_path": text}


def _assistant_content(result: Any) -> str:
    if isinstance(result, str):
        return result
    return json.dumps(result, ensure_ascii=False, default=str)


def _cancel_task(run_id: str) -> None:
    task = _RUN_TASKS.get(run_id)
    if task is not None and not task.done():
        task.cancel()


def create_app(
    store: ProtocolStore,
    registry: dict[str, RunHandler],
    *,
    api_key: str = "",
    lifespan: Callable[[FastAPI], AsyncGenerator[None]] | None = None,
) -> FastAPI:
    """Build the protocol app. ``registry`` is mutable: production wiring
    populates it inside the lifespan once model/checkpointer resources exist."""

    def authorize(request: Request) -> None:
        if api_key and request.headers.get("authorization", "") != f"Bearer {api_key}":
            raise HTTPException(status_code=401, detail="Invalid bearer token")

    async def _execute_run(
        run_id: str, thread_id: str, assistant_id: str, payload: dict[str, Any]
    ) -> None:
        handler = registry[assistant_id]
        await store.update_run(run_id, "running")
        try:
            result = await handler(payload, thread_id)
        except asyncio.CancelledError:
            await store.update_run(run_id, "cancelled")
            raise
        except Exception as error:  # noqa: BLE001 - surface as run error per protocol
            await store.update_run(run_id, "error", f"{type(error).__name__}: {error}")
            return
        thread = await store.get_thread(thread_id) or {"messages": []}
        messages = list(thread["messages"]) + [
            {"role": "assistant", "content": _assistant_content(result)}
        ]
        await store.set_thread_result(thread_id, messages)
        await store.update_run(run_id, "success")

    @asynccontextmanager
    async def _default_lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        await store.setup()
        yield

    app = FastAPI(title="Compony Agents protocol server", lifespan=lifespan or _default_lifespan)

    @app.get("/ok")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    @app.post("/threads", dependencies=[Depends(authorize)])
    async def create_thread() -> dict[str, Any]:
        return await store.create_thread(str(uuid.uuid4()))

    @app.post("/threads/{thread_id}/runs", dependencies=[Depends(authorize)])
    async def create_run(thread_id: str, request: Request) -> dict[str, Any]:
        if await store.get_thread(thread_id) is None:
            raise HTTPException(status_code=404, detail="Thread not found")
        body = await request.json()
        if body.get("multitask_strategy") == "interrupt":
            for cancelled_run_id in await store.cancel_active_runs(thread_id):
                _cancel_task(cancelled_run_id)

        text, payload = extract_user_payload(body)
        if text:
            await store.append_thread_message(thread_id, "user", text)

        assistant_id = body.get("assistant_id") or ""
        if assistant_id not in registry:
            known = ", ".join(sorted(registry)) or "(none)"
            raise HTTPException(
                status_code=404,
                detail=f"Unknown assistant_id {assistant_id!r}. Registered: {known}",
            )

        run = await store.create_run(str(uuid.uuid4()), thread_id, assistant_id)
        task = asyncio.create_task(
            _execute_run(run["run_id"], thread_id, assistant_id, payload),
            name=f"protocol-run-{run['run_id']}",
        )
        _RUN_TASKS[run["run_id"]] = task
        task.add_done_callback(lambda _t, rid=run["run_id"]: _RUN_TASKS.pop(rid, None))
        return run

    @app.get("/threads/{thread_id}/runs/{run_id}", dependencies=[Depends(authorize)])
    async def get_run(thread_id: str, run_id: str) -> dict[str, Any]:
        run = await store.get_run(run_id)
        if run is None or run["thread_id"] != thread_id:
            raise HTTPException(status_code=404, detail="Run not found")
        return run

    @app.get("/threads/{thread_id}", dependencies=[Depends(authorize)])
    async def get_thread(thread_id: str) -> dict[str, Any]:
        thread = await store.get_thread(thread_id)
        if thread is None:
            raise HTTPException(status_code=404, detail="Thread not found")
        return thread

    @app.post("/threads/{thread_id}/runs/{run_id}/cancel", dependencies=[Depends(authorize)])
    async def cancel_run(thread_id: str, run_id: str) -> dict[str, Any]:
        run = await store.get_run(run_id)
        if run is None or run["thread_id"] != thread_id:
            raise HTTPException(status_code=404, detail="Run not found")
        _cancel_task(run_id)
        updated = await store.update_run(run_id, "cancelled")
        return updated or {**run, "status": "cancelled"}

    return app


def build_handler_registry(
    businesses: Sequence[ModuleType],
    handlers_for: Callable[[ModuleType], Mapping[str, RunHandler]],
) -> dict[str, RunHandler]:
    """Merge hosted businesses into one assistant registry, rejecting any drift.

    One instance may host several businesses, so two things must hold before the first
    run: each business serves exactly the background graph ids it declares
    (``spec.validate_task_handlers``), and no assistant id is claimed twice. Both are
    startup errors here rather than a mid-run ``Unknown assistant`` for the user.
    """
    registry: dict[str, RunHandler] = {}
    for business in businesses:
        declared = subagent_spec.specs_of(business)
        if declared:
            subagent_spec.validate_specs(business.NAME, declared)
            if not subagent_spec.is_async_business(business):
                raise RuntimeError(
                    f"Agent Protocol server cannot host synchronous business {business.NAME!r}."
                )
        else:
            subagent_spec.is_async_business(business)
        handlers = dict(handlers_for(business))
        subagent_spec.validate_task_handlers(business, handlers)
        for graph_id, handler in handlers.items():
            if graph_id in registry:
                raise RuntimeError(
                    f"assistant_id {graph_id!r} is claimed by two hosted businesses; "
                    f"graph ids must be namespaced '<biz>.<workflow>'."
                )
            registry[graph_id] = handler
    return registry


def build_production_app() -> FastAPI:
    """Protocol server instance hosting one or more async businesses."""
    from langchain_openai import ChatOpenAI

    from compony_agents.persistence import get_postgres_resources
    from compony_agents.settings import get_settings
    from compony_agents.subagents.registry import protocol_businesses

    settings = get_settings()
    if not settings.database_url:
        raise RuntimeError("The protocol server requires DATABASE_URL (platform database).")
    businesses = protocol_businesses(settings)
    resources = get_postgres_resources(settings.database_url)
    store = ProtocolStore(resources.async_pool)
    registry: dict[str, RunHandler] = {}

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        resources.setup()
        await resources.setup_async()
        await store.setup()
        chat_kwargs: dict[str, object] = {}
        if getattr(settings, "model_disable_thinking", True):
            chat_kwargs["extra_body"] = {"think": False}
        model = ChatOpenAI(
            model=settings.openai_model,
            api_key=settings.litellm_master_key,
            base_url=settings.openai_base_url,
            **chat_kwargs,
        )
        registry.update(
            build_handler_registry(
                businesses,
                lambda business: business.task_handlers(model, resources.checkpointer),
            )
        )
        try:
            yield
        finally:
            await resources.aclose()

    return create_app(store, registry, api_key=settings.protocol_api_key, lifespan=lifespan)


def main() -> None:
    import uvicorn

    from compony_agents.settings import get_settings

    settings = get_settings()
    uvicorn.run(
        build_production_app(),
        host=settings.protocol_server_host,
        port=settings.protocol_server_port,
    )


if __name__ == "__main__":
    main()
