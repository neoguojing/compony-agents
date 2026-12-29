"""Minimal self-hosted Agent Protocol server framework.

Implements exactly the endpoints the LangGraph SDK drives from
``AsyncSubAgentMiddleware``:

    GET  /ok
    POST /threads
    POST /threads/{thread_id}/runs
    GET  /threads/{thread_id}/runs/{run_id}
    GET  /threads/{thread_id}
    POST /threads/{thread_id}/runs/{run_id}/cancel

This module is the common layer shared by all businesses. Each business
declares a :class:`~compony_agents.protocol_server.interface.SubagentServer`
subclass and starts it in its own process via :func:`run_server`.
"""

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request

from compony_agents.protocol_server.interface import RunHandler, SubagentServer
from compony_agents.protocol_server.store import ACTIVE_RUN_STATUSES, ProtocolStore

WEBHOOK_TIMEOUT_SECONDS = 10.0
logger = logging.getLogger(__name__)

__all__ = [
    "RunHandler",
    "SubagentServer",
    "build_server_app",
    "create_app",
    "extract_parent_thread_id",
    "extract_user_payload",
    "extract_webhook_url",
    "post_webhook",
    "resolve_server_bind",
    "run_server",
]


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


def extract_webhook_url(body: Mapping[str, Any]) -> str | None:
    """Return the completion webhook URL from a run request body, if present."""
    raw = body.get("webhook")
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str):
        raise ValueError("webhook must be a URL string.")
    parsed = urlsplit(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"Invalid webhook URL: {raw!r}")
    return raw


def extract_parent_thread_id(body: Mapping[str, Any]) -> str | None:
    """Return the launching parent thread id carried by an async run request."""
    config = body.get("config")
    if isinstance(config, Mapping):
        configurable = config.get("configurable")
        if isinstance(configurable, Mapping):
            parent = configurable.get("deepagents_parent")
            if isinstance(parent, Mapping):
                parent_thread_id = parent.get("thread_id")
                if isinstance(parent_thread_id, str) and parent_thread_id:
                    return parent_thread_id
    metadata = body.get("metadata")
    if isinstance(metadata, Mapping):
        parent_thread_id = metadata.get("parent_thread_id")
        if isinstance(parent_thread_id, str) and parent_thread_id:
            return parent_thread_id
    parent_thread_id = body.get("parent_thread_id")
    if isinstance(parent_thread_id, str) and parent_thread_id:
        return parent_thread_id
    return None


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    try:
        return json.loads(json.dumps(value, ensure_ascii=False, default=str))
    except (TypeError, ValueError):
        return str(value)


async def post_webhook(
    webhook: str,
    payload: Mapping[str, Any],
    *,
    api_key: str = "",
    timeout: float = WEBHOOK_TIMEOUT_SECONDS,
) -> None:
    """POST a run-completion callback to the registered webhook URL."""
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(webhook, json=payload, headers=headers)
        response.raise_for_status()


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

    async def _notify_webhook(
        webhook: str | None,
        *,
        run_id: str,
        thread_id: str,
        status: str,
        result: Any = None,
        error: str | None = None,
        parent_thread_id: str | None = None,
    ) -> None:
        if not webhook:
            return
        payload = {
            "event": "agent.run.finished",
            "run_id": run_id,
            "thread_id": thread_id,
            "assistant_id": assistant_id,
            "status": status,
            "result": _jsonable(result),
            "error": error,
            "parent_thread_id": parent_thread_id,
        }
        try:
            await post_webhook(webhook, payload, api_key=api_key)
        except Exception:  # noqa: BLE001 - callback failure never changes run outcome
            logger.warning(
                "Webhook callback failed for run %s -> %s",
                run_id,
                webhook,
                exc_info=True,
            )

    async def _execute_run(
        run_id: str,
        thread_id: str,
        payload: dict[str, Any],
        *,
        webhook: str | None = None,
        parent_thread_id: str | None = None,
    ) -> None:
        await store.update_run(run_id, "running")
        try:
            result = await handler(payload, thread_id)
        except asyncio.CancelledError:
            await store.update_run(run_id, "cancelled")
            await _notify_webhook(
                webhook,
                run_id=run_id,
                thread_id=thread_id,
                status="cancelled",
                parent_thread_id=parent_thread_id,
            )
            raise
        except Exception as error:  # noqa: BLE001 - surface as run error per protocol
            error_text = f"{type(error).__name__}: {error}"
            await store.update_run(run_id, "error", error_text)
            await _notify_webhook(
                webhook,
                run_id=run_id,
                thread_id=thread_id,
                status="error",
                error=error_text,
                parent_thread_id=parent_thread_id,
            )
            return
        thread = await store.get_thread(thread_id) or {"messages": []}
        messages = list(thread["messages"]) + [
            {"role": "assistant", "content": _assistant_content(result)}
        ]
        await store.set_thread_result(thread_id, messages)
        await store.update_run(run_id, "success")
        await _notify_webhook(
            webhook,
            run_id=run_id,
            thread_id=thread_id,
            status="success",
            result=result,
            parent_thread_id=parent_thread_id,
        )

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
        try:
            webhook = extract_webhook_url(body)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from None
        parent_thread_id = extract_parent_thread_id(body)
        if body.get("multitask_strategy") == "interrupt":
            for cancelled_run_id in await store.cancel_active_runs(thread_id):
                cancel_task(cancelled_run_id)
        if text:
            await store.append_thread_message(thread_id, "user", text)

        run = await store.create_run(str(uuid.uuid4()), thread_id, assistant_id)
        task = asyncio.create_task(
            _execute_run(
                run["run_id"],
                thread_id,
                payload,
                webhook=webhook,
                parent_thread_id=parent_thread_id,
            ),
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


def build_server_app(server: SubagentServer, *, settings: Any | None = None) -> FastAPI:
    """Build the protocol app for one business-owned server definition."""
    from compony_agents.model import create_chat_model
    from compony_agents.persistence import get_postgres_resources
    from compony_agents.settings import get_settings

    settings = settings or get_settings()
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
            handlers["run"] = server.create_handler(model, resources.checkpointer, settings)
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
        server.graph_id,
        dispatch,
        api_key=settings.protocol_api_key,
        lifespan=lifespan,
    )


def resolve_server_bind(server: SubagentServer, settings: Any) -> tuple[str, int]:
    """Resolve host/port for one business server process.

    Uses the typed ``Settings.protocol_server_bind()`` mapping: the resume
    business reads ``RESUME_PROTOCOL_SERVER_HOST/PORT`` and other businesses
    fall back to ``PROTOCOL_SERVER_HOST/PORT``.
    """
    return settings.protocol_server_bind(server.business_id)


def run_server(
    server: SubagentServer,
    *,
    settings: Any | None = None,
    host: str | None = None,
    port: int | None = None,
) -> None:
    """Start one business protocol server process."""
    import uvicorn

    from compony_agents.settings import get_settings

    settings = settings or get_settings()
    bind_host, bind_port = resolve_server_bind(server, settings)
    uvicorn.run(
        build_server_app(server, settings=settings),
        host=host or bind_host,
        port=port or bind_port,
    )
