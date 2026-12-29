import json
import logging
import re
import uuid
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from hmac import compare_digest
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, ConfigDict, Field

from compony_agents.agui import get_main_graph, register_agui_endpoint
from compony_agents.persistence import get_postgres_resources
from compony_agents.settings import Settings, get_settings
from compony_agents.subagents.registry import get_registry

# Maximum accepted upload size (20 MiB); enforced while streaming to disk.
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
_UPLOAD_CHUNK_SIZE = 1024 * 1024
_UNSAFE_FILENAME_CHARS = re.compile(r"[^\w.\-()]+", re.UNICODE)
logger = logging.getLogger(__name__)


class FileUploadResponse(BaseModel):
    """Stored upload location for passing to a business subagent."""

    business: str
    file_name: str
    stored_file_name: str
    file_path: str
    size_bytes: int
    content_type: str | None = None


class AgentRunWebhookPayload(BaseModel):
    """Completion callback posted by a business protocol server."""

    model_config = ConfigDict(extra="allow")

    event: str | None = None
    run_id: str | None = None
    thread_id: str = Field(min_length=1)
    assistant_id: str | None = None
    status: str = "success"
    result: Any = None
    error: str | None = None
    parent_thread_id: str | None = None


class AgentRunWebhookResponse(BaseModel):
    """Outcome of feeding a background run result into the main graph."""

    status: str
    thread_id: str
    run_id: str | None = None
    assistant_id: str | None = None
    reply: str | None = None


def _authorize_upload(request: Request) -> None:
    expected_key = get_settings().agui_api_key
    if expected_key and not compare_digest(
        request.headers.get("authorization", ""), f"Bearer {expected_key}"
    ):
        raise HTTPException(status_code=401, detail="Invalid bearer token")


def _authorize_protocol_webhook(request: Request) -> None:
    expected_key = get_settings().protocol_api_key
    if expected_key and not compare_digest(
        request.headers.get("authorization", ""), f"Bearer {expected_key}"
    ):
        raise HTTPException(status_code=401, detail="Invalid bearer token")


def _sanitize_upload_filename(filename: str | None) -> str:
    raw = (filename or "").strip().replace("\\", "/").replace("\x00", "")
    name = raw.rsplit("/", 1)[-1]
    name = _UNSAFE_FILENAME_CHARS.sub("_", name).strip(" .")
    if not name:
        raise HTTPException(status_code=400, detail="Uploaded file must have a valid filename.")
    if len(name) > 200:
        path = Path(name)
        suffix = path.suffix[:32]
        name = f"{path.stem[: 200 - len(suffix)]}{suffix}"
    return name


def _resolve_upload_dir(settings: Settings, business: str) -> Path:
    try:
        get_registry().get(business)
    except LookupError:
        raise HTTPException(status_code=404, detail=f"Unknown business: {business!r}") from None
    try:
        directory = settings.business_file_dir(business)
    except LookupError as error:
        raise HTTPException(status_code=503, detail=str(error)) from None
    directory = directory.expanduser()
    try:
        directory.mkdir(parents=True, exist_ok=True)
        resolved = directory.resolve()
    except OSError as error:
        raise HTTPException(
            status_code=503,
            detail=f"Upload directory is unavailable: {error}",
        ) from None
    if not resolved.is_dir():
        raise HTTPException(status_code=503, detail="Upload directory is not a directory.")
    return resolved


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    database_url = get_settings().database_url
    if not database_url:
        yield
        return
    resources = get_postgres_resources(database_url)
    try:
        resources.setup()
        await resources.setup_async()
    except Exception as error:
        raise RuntimeError(
            "DATABASE_URL is configured but PostgreSQL is not reachable. "
            "Start the database (see develop.md) or set DATABASE_URL to an empty "
            "value to run with in-process checkpoint/store."
        ) from error
    try:
        yield
    finally:
        await resources.aclose()


app = FastAPI(title="Compony Agents", version="0.1.0", lifespan=lifespan)
settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip() for origin in settings.agui_allowed_origins.split(",") if origin.strip()
    ],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)
register_agui_endpoint(app)


@app.get("/healthz", tags=["operations"])
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/files", response_model=FileUploadResponse, tags=["files"])
def upload_file(
    file: Annotated[
        UploadFile,
        File(description="File to store in the business file directory."),
    ],
    business: Annotated[
        str,
        Form(description="Business id whose file directory receives the file."),
    ] = "resume",
    _: Annotated[None, Depends(_authorize_upload)] = None,
) -> FileUploadResponse:
    """Store an uploaded file in the business's shared file directory.

    The returned ``file_path`` is an absolute server-side path that can be passed to
    the supervisor (``/agent``) or a business protocol server for background parsing.
    """
    current_settings = get_settings()
    upload_dir = _resolve_upload_dir(current_settings, business)
    file_name = _sanitize_upload_filename(file.filename)

    stem = Path(file_name).stem[:120] or "file"
    suffix = Path(file_name).suffix[:32]
    stored_file_name = f"{stem}-{uuid.uuid4().hex[:12]}{suffix}"
    final_path = upload_dir / stored_file_name
    try:
        final_path.relative_to(upload_dir)
    except ValueError as error:  # pragma: no cover - defensive path containment check
        raise HTTPException(status_code=400, detail="Invalid upload path.") from error
    temp_path = upload_dir / f".{stored_file_name}.part"

    size_bytes = 0
    try:
        with temp_path.open("wb") as destination:
            while chunk := file.file.read(_UPLOAD_CHUNK_SIZE):
                size_bytes += len(chunk)
                if size_bytes > MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail=(
                            f"Uploaded file exceeds the maximum size of {MAX_UPLOAD_BYTES} bytes."
                        ),
                    )
                destination.write(chunk)
        if size_bytes == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")
        temp_path.replace(final_path)
    except HTTPException:
        temp_path.unlink(missing_ok=True)
        raise
    except OSError as error:
        temp_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=500, detail=f"Failed to store uploaded file: {error}"
        ) from None
    finally:
        file.file.close()

    return FileUploadResponse(
        business=business,
        file_name=file_name,
        stored_file_name=stored_file_name,
        file_path=str(final_path),
        size_bytes=size_bytes,
        content_type=file.content_type,
    )


def _format_agent_run_callback_message(payload: AgentRunWebhookPayload) -> str:
    lines = [
        "[后台任务完成回调]",
        f"assistant_id: {payload.assistant_id or ''}",
        f"thread_id: {payload.thread_id}",
        f"run_id: {payload.run_id or ''}",
        f"status: {payload.status}",
    ]
    if payload.parent_thread_id:
        lines.append(f"parent_thread_id: {payload.parent_thread_id}")
    if payload.error:
        lines.append(f"error: {payload.error}")
    if payload.result is not None:
        result_text = (
            payload.result
            if isinstance(payload.result, str)
            else json.dumps(payload.result, ensure_ascii=False, default=str)
        )
        lines.append(f"result:\n{result_text}")
    lines.append("请根据以上后台任务结果继续处理并回复用户。")
    return "\n".join(lines)


def _last_message_text(state: Any) -> str | None:
    if not isinstance(state, Mapping):
        return None
    messages = state.get("messages")
    if not messages:
        return None
    last = messages[-1]
    content = last.get("content") if isinstance(last, Mapping) else getattr(last, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, Mapping))
    return str(content) if content is not None else None


@app.post(
    "/api/webhooks/agent-run",
    response_model=AgentRunWebhookResponse,
    tags=["webhooks"],
)
async def receive_agent_run_webhook(
    payload: AgentRunWebhookPayload,
    _: Annotated[None, Depends(_authorize_protocol_webhook)] = None,
) -> AgentRunWebhookResponse:
    """Receive a completed background run and continue the main graph.

    A business protocol server posts the terminal run result here (the URL comes
    from the ``AsyncSubAgent.webhook`` registration). The callback is converted
    into a user message on the parent conversation thread (``parent_thread_id``
    when present, otherwise ``thread_id``) and passed to the shared compiled main
    graph through ``ainvoke``.
    """
    target_thread_id = payload.parent_thread_id or payload.thread_id
    content = _format_agent_run_callback_message(payload)
    graph = get_main_graph()
    config = {
        "configurable": {"thread_id": target_thread_id},
        "recursion_limit": get_settings().agent_recursion_limit,
    }
    try:
        state = await graph.ainvoke(
            {"messages": [HumanMessage(content=content)]},
            config=config,
        )
    except Exception as error:
        logger.exception("Main graph invocation failed for webhook run %s", payload.run_id)
        raise HTTPException(
            status_code=502,
            detail=f"Main agent invocation failed: {error}",
        ) from error
    return AgentRunWebhookResponse(
        status="processed",
        thread_id=target_thread_id,
        run_id=payload.run_id,
        assistant_id=payload.assistant_id,
        reply=_last_message_text(state),
    )


@app.get("/agents", tags=["agents"])
def list_agents() -> dict[str, object]:
    settings = get_settings()
    registry = get_registry()
    businesses = registry.enabled_businesses(settings)
    sync_businesses = registry.synchronous_businesses(businesses)
    agents: list[dict[str, object]] = []
    for business in sync_businesses:
        configs = business.subagent_configs()
        agents.append(
            {
                "business": business.name,
                "subagents": [subagent["name"] for subagent in configs],
                "skills": sorted(
                    {skill for subagent in configs for skill in (subagent.get("skills") or [])}
                ),
            }
        )
    async_by_business: dict[str, list[str]] = {
        business.name: [spec["name"] for spec in business.async_subagent_configs()]
        for business in businesses
    }
    return {
        "agents": agents,
        "async_subagents": async_by_business,
        "registered_businesses": registry.names,
    }
