"""PostgreSQL persistence for Agent Protocol threads and runs."""

import json
from datetime import UTC, datetime
from typing import Any

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

RUN_COLUMNS = "run_id, thread_id, assistant_id, status, created_at, error"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS protocol_threads (
    thread_id  TEXT PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL,
    messages   JSONB NOT NULL DEFAULT '[]',
    values_    JSONB NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS protocol_runs (
    run_id       TEXT PRIMARY KEY,
    thread_id    TEXT NOT NULL REFERENCES protocol_threads(thread_id) ON DELETE CASCADE,
    assistant_id TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'pending',
    created_at   TIMESTAMPTZ NOT NULL,
    error        TEXT
);
"""

# Agent Protocol run lifecycle used by the deepagents middleware.
ACTIVE_RUN_STATUSES = ("pending", "running")
TERMINAL_RUN_STATUSES = ("success", "error", "cancelled")


def _now() -> str:
    return datetime.now(UTC).isoformat()


class ProtocolStore:
    """Thread/run bookkeeping on the platform PostgreSQL database."""

    def __init__(self, pool: AsyncConnectionPool):
        self._pool = pool

    async def setup(self) -> None:
        async with self._pool.connection() as conn:
            for statement in filter(None, (s.strip() for s in _SCHEMA.split(";"))):
                await conn.execute(statement)

    async def create_thread(self, thread_id: str) -> dict[str, Any]:
        now = _now()
        async with self._pool.connection() as conn:
            await conn.execute(
                "INSERT INTO protocol_threads (thread_id, created_at) VALUES (%s, %s)",
                (thread_id, now),
            )
        return {
            "thread_id": thread_id,
            "created_at": now,
            "messages": [],
            "values": {},
        }

    async def get_thread(self, thread_id: str) -> dict[str, Any] | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT thread_id, created_at, messages, values_ FROM protocol_threads "
                "WHERE thread_id = %s",
                (thread_id,),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        return {
            "thread_id": row["thread_id"],
            "created_at": row["created_at"].isoformat(),
            "messages": _as_json(row["messages"], []),
            "values": _as_json(row["values_"], {}),
        }

    async def append_thread_message(self, thread_id: str, role: str, content: str) -> None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT messages FROM protocol_threads WHERE thread_id = %s FOR UPDATE",
                (thread_id,),
            )
            row = await cur.fetchone()
            if row is None:
                return
            messages = _as_json(row["messages"], [])
            messages.append({"role": role, "content": content})
            await conn.execute(
                "UPDATE protocol_threads SET messages = %s::jsonb WHERE thread_id = %s",
                (json.dumps(messages), thread_id),
            )

    async def set_thread_result(self, thread_id: str, messages: list[dict[str, Any]]) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(
                "UPDATE protocol_threads SET messages = %s::jsonb, values_ = %s::jsonb "
                "WHERE thread_id = %s",
                (json.dumps(messages), json.dumps({"messages": messages}), thread_id),
            )

    async def create_run(self, run_id: str, thread_id: str, assistant_id: str) -> dict[str, Any]:
        now = _now()
        async with self._pool.connection() as conn:
            await conn.execute(
                "INSERT INTO protocol_runs (run_id, thread_id, assistant_id, created_at) "
                "VALUES (%s, %s, %s, %s)",
                (run_id, thread_id, assistant_id, now),
            )
        return {
            "run_id": run_id,
            "thread_id": thread_id,
            "assistant_id": assistant_id,
            "status": "pending",
            "created_at": now,
            "error": None,
        }

    async def get_run(self, run_id: str) -> dict[str, Any] | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                f"SELECT {RUN_COLUMNS} FROM protocol_runs WHERE run_id = %s",
                (run_id,),
            )
            row = await cur.fetchone()
        return _serialize_run(row) if row else None

    async def list_active_runs(self, thread_id: str) -> list[dict[str, Any]]:
        placeholders = ", ".join(["%s"] * len(ACTIVE_RUN_STATUSES))
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                f"SELECT {RUN_COLUMNS} FROM protocol_runs "
                f"WHERE thread_id = %s AND status IN ({placeholders})",
                (thread_id, *ACTIVE_RUN_STATUSES),
            )
            rows = await cur.fetchall()
        return [_serialize_run(row) for row in rows]

    async def update_run(
        self, run_id: str, status: str, error: str | None = None
    ) -> dict[str, Any] | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "UPDATE protocol_runs SET status = %s, error = %s WHERE run_id = %s "
                "RETURNING " + RUN_COLUMNS,
                (status, error, run_id),
            )
            row = await cur.fetchone()
        return _serialize_run(row) if row else None

    async def cancel_active_runs(self, thread_id: str) -> list[str]:
        placeholders = ", ".join(["%s"] * len(ACTIVE_RUN_STATUSES))
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                f"UPDATE protocol_runs SET status = 'cancelled' "
                f"WHERE thread_id = %s AND status IN ({placeholders}) "
                f"RETURNING run_id",
                (thread_id, *ACTIVE_RUN_STATUSES),
            )
            rows = await cur.fetchall()
        return [row["run_id"] for row in rows]


def _serialize_run(row: Any) -> dict[str, Any]:
    return {
        "run_id": row["run_id"],
        "thread_id": row["thread_id"],
        "assistant_id": row["assistant_id"],
        "status": row["status"],
        "created_at": row["created_at"].isoformat(),
        "error": row["error"],
    }


def _as_json(value: Any, default: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str):
        return json.loads(value or json.dumps(default))
    return default


def build_pool(database_url: str) -> AsyncConnectionPool:
    return AsyncConnectionPool(
        database_url,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        min_size=1,
        max_size=5,
        open=False,
    )
