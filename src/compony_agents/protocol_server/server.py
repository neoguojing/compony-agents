"""Minimal self-hosted Agent Protocol server for one async subagent graph.

Implements exactly the endpoints the LangGraph SDK drives from
``AsyncSubAgentMiddleware``:

    GET  /ok
    POST /threads
    POST /threads/{thread_id}/runs
    GET  /threads/{thread_id}/runs/{run_id}
    GET  /threads/{thread_id}
    POST /threads/{thread_id}/runs/{run_id}/cancel

Each async subagent gets its own protocol server instance/app bound to one
``graph_id`` (the Agent Protocol ``assistant_id``) and its run handler.
"""

import asyncio
import json
import sys
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request

from compony_agents.protocol_server.store import ACTIVE_RUN_STATUSES, ProtocolStore

RunHandler = Callable[[dict[str, Any], str], Awaitable[Any]]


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


def create_app(
    store: ProtocolStore,
    assistant_id: str,
    handler: RunHandler,
    *,
    api_key: str = "",
    lifespan: Callable[[FastAPI], AsyncGenerator[None]] | None = None,
) -> FastAPI:
    """Build the protocol app for one async subagent (``assistant_id`` + handler)."""
    # run_id -> executor task; kept per app so each server owns its own runs and
    # cancel actually interrupts the running coroutine.
    run_tasks: dict[str, asyncio.Task[Any]] = {}

    def cancel_task(run_id: str) -> None:
        task = run_tasks.get(run_id)
        if task is not None and not task.done():
            task.cancel()

    def authorize(request: Request) -> None:
        if api_key and request.headers.get("authorization", "") != f"Bearer {api_key}":
            raise HTTPException(status_code=401, detail="Invalid bearer token")

    async def _execute_run(run_id: str, thread_id: str, payload: dict[str, Any]) -> None:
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
        requested = body.get("assistant_id") or ""
        if requested != assistant_id:
            raise HTTPException(
                status_code=404,
                detail=(f"Unknown assistant_id {requested!r}. This server hosts {assistant_id!r}."),
            )

        text, payload = extract_user_payload(body)
        if body.get("multitask_strategy") == "interrupt":
            for cancelled_run_id in await store.cancel_active_runs(thread_id):
                cancel_task(cancelled_run_id)
        if text:
            await store.append_thread_message(thread_id, "user", text)

        run = await store.create_run(str(uuid.uuid4()), thread_id, assistant_id)
        task = asyncio.create_task(
            _execute_run(run["run_id"], thread_id, payload),
            name=f"protocol-run-{run['run_id']}",
        )
        run_tasks[run["run_id"]] = task
        task.add_done_callback(lambda _t, rid=run["run_id"]: run_tasks.pop(rid, None))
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
        if run["status"] not in ACTIVE_RUN_STATUSES:
            return run
        cancel_task(run_id)
        updated = await store.update_run(run_id, "cancelled")
        return updated or {**run, "status": "cancelled"}

    return app


def build_server_app(graph_id: str, *, settings: Any | None = None) -> FastAPI:
    """Build an independent protocol server app for one async subagent graph."""
    from compony_agents.model import create_chat_model
    from compony_agents.persistence import get_postgres_resources
    from compony_agents.protocol_server.servers import get_server
    from compony_agents.settings import get_settings

    settings = settings or get_settings()
    server = get_server(graph_id)
    if not settings.database_url:
        raise RuntimeError("The protocol server requires DATABASE_URL (platform database).")
    resources = get_postgres_resources(settings.database_url)
    store = ProtocolStore(resources.async_pool)
    handlers: dict[str, RunHandler] = {}

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        try:
            resources.setup()
            await resources.setup_async()
            await store.setup()
            model = create_chat_model(settings)
            handlers["run"] = server.build_handler(model, resources.checkpointer, settings)
            yield
        finally:
            await resources.aclose()

    async def dispatch(payload: dict[str, Any], task_id: str) -> Any:
        try:
            run_handler = handlers["run"]
        except KeyError:
            raise RuntimeError("Protocol server handler is not initialized.") from None
        return await run_handler(payload, task_id)

    return create_app(
        store,
        graph_id,
        dispatch,
        api_key=settings.protocol_api_key,
        lifespan=lifespan,
    )


def build_production_app(graph_id: str | None = None) -> FastAPI:
    """Protocol server app for one async subagent graph (``graph_id``)."""
    from compony_agents.settings import get_settings

    settings = get_settings()
    selected = graph_id or settings.protocol_graph_id
    if not selected:
        raise RuntimeError(
            "An async subagent graph id is required (CLI argument or PROTOCOL_GRAPH_ID)."
        )
    return build_server_app(selected, settings=settings)


def main(graph_id: str | None = None) -> None:
    import uvicorn

    from compony_agents.settings import get_settings

    settings = get_settings()
    selected = graph_id or (sys.argv[1] if len(sys.argv) > 1 else None)
    uvicorn.run(
        build_production_app(selected),
        host=settings.protocol_server_host,
        port=settings.protocol_server_port,
    )


if __name__ == "__main__":
    main()
