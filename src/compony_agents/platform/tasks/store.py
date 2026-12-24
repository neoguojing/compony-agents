"""PostgreSQL-backed queue for durable, resumable workflow tasks."""

import json
import uuid
from datetime import datetime
from typing import Any, Literal

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS agent_tasks (
    id UUID PRIMARY KEY,
    module_id TEXT NOT NULL,
    workflow_id TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    payload JSONB NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    result JSONB,
    error TEXT,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL,
    locked_at TIMESTAMPTZ,
    locked_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMPTZ
)
"""
_CREATE_QUEUE_INDEX = """
CREATE INDEX IF NOT EXISTS agent_tasks_queue_idx
ON agent_tasks (status, created_at)
"""


class AgentTask(BaseModel):
    id: str
    module_id: str
    workflow_id: str
    owner_id: str
    payload: dict[str, Any]
    status: Literal["queued", "running", "succeeded", "failed"]
    result: Any = None
    error: str | None = None
    attempt_count: int
    max_attempts: int
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


def _from_row(row: dict[str, Any]) -> AgentTask:
    return AgentTask.model_validate({**row, "id": str(row["id"])})


def _json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


class PostgresTaskStore:
    """Atomic queue operations using PostgreSQL row locking and worker leases."""

    def __init__(self, pool: ConnectionPool[Any]):
        self.pool = pool

    def setup(self) -> None:
        with self.pool.connection() as connection:
            connection.execute(_CREATE_TABLE)
            connection.execute(_CREATE_QUEUE_INDEX)

    def submit(
        self,
        *,
        module_id: str,
        workflow_id: str,
        owner_id: str,
        payload: dict[str, Any],
        max_attempts: int = 3,
    ) -> AgentTask:
        if not owner_id:
            raise ValueError("owner_id must not be empty.")
        if not 1 <= max_attempts <= 10:
            raise ValueError("max_attempts must be between 1 and 10.")
        task_id = uuid.uuid4()
        with self.pool.connection() as connection:
            row = connection.execute(
                """
                INSERT INTO agent_tasks (
                    id, module_id, workflow_id, owner_id, payload, status, max_attempts
                )
                VALUES (%s, %s, %s, %s, %s, 'queued', %s)
                RETURNING *
                """,
                (task_id, module_id, workflow_id, owner_id, Jsonb(payload), max_attempts),
            ).fetchone()
        return _from_row(row)

    def get(self, task_id: str, owner_id: str) -> AgentTask | None:
        with self.pool.connection() as connection:
            row = connection.execute(
                "SELECT * FROM agent_tasks WHERE id = %s AND owner_id = %s",
                (task_id, owner_id),
            ).fetchone()
        return _from_row(row) if row else None

    def claim(self, worker_id: str, lease_seconds: int) -> AgentTask | None:
        if lease_seconds < 1:
            raise ValueError("lease_seconds must be at least 1.")
        with self.pool.connection() as connection:
            connection.execute(
                """
                UPDATE agent_tasks
                SET status = 'failed',
                    error = COALESCE(error, 'Worker lease expired after the final attempt.'),
                    locked_at = NULL,
                    locked_by = NULL,
                    completed_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                WHERE status = 'running'
                  AND attempt_count >= max_attempts
                  AND locked_at < CURRENT_TIMESTAMP - (%s * INTERVAL '1 second')
                """,
                (lease_seconds,),
            )
            row = connection.execute(
                """
                WITH candidate AS (
                    SELECT id
                    FROM agent_tasks
                    WHERE attempt_count < max_attempts
                      AND (
                            status = 'queued'
                            OR (
                                status = 'running'
                                AND locked_at < CURRENT_TIMESTAMP - (%s * INTERVAL '1 second')
                            )
                      )
                    ORDER BY created_at
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                )
                UPDATE agent_tasks AS task
                SET status = 'running',
                    attempt_count = task.attempt_count + 1,
                    locked_at = CURRENT_TIMESTAMP,
                    locked_by = %s,
                    error = NULL,
                    updated_at = CURRENT_TIMESTAMP
                FROM candidate
                WHERE task.id = candidate.id
                RETURNING task.*
                """,
                (lease_seconds, worker_id),
            ).fetchone()
        return _from_row(row) if row else None

    def heartbeat(self, task_id: str, worker_id: str) -> None:
        with self.pool.connection() as connection:
            result = connection.execute(
                """
                UPDATE agent_tasks
                SET locked_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
                WHERE id = %s AND status = 'running' AND locked_by = %s
                """,
                (task_id, worker_id),
            )
        if result.rowcount != 1:
            raise LookupError(f"Task lease was lost: {task_id}")

    def complete(self, task_id: str, worker_id: str, result: Any) -> None:
        with self.pool.connection() as connection:
            cursor = connection.execute(
                """
                UPDATE agent_tasks
                SET status = 'succeeded', result = %s, locked_at = NULL, locked_by = NULL,
                    completed_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
                WHERE id = %s AND status = 'running' AND locked_by = %s
                """,
                (Jsonb(_json_safe(result)), task_id, worker_id),
            )
        if cursor.rowcount != 1:
            raise LookupError(f"Task lease was lost before completion: {task_id}")

    def fail(self, task_id: str, worker_id: str, error: str) -> None:
        with self.pool.connection() as connection:
            cursor = connection.execute(
                """
                UPDATE agent_tasks
                SET status = CASE
                        WHEN attempt_count < max_attempts THEN 'queued'
                        ELSE 'failed'
                    END,
                    error = %s,
                    locked_at = NULL,
                    locked_by = NULL,
                    completed_at = CASE
                        WHEN attempt_count < max_attempts THEN NULL
                        ELSE CURRENT_TIMESTAMP
                    END,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s AND status = 'running' AND locked_by = %s
                """,
                (error[:4000], task_id, worker_id),
            )
        if cursor.rowcount != 1:
            raise LookupError(f"Task lease was lost before failure recording: {task_id}")
