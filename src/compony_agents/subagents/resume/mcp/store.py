"""PostgreSQL persistence used by the resume MCP service."""

import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from compony_agents.subagents.resume.models import ResumeCreate, ResumeRecord, ResumeUpdate
from compony_agents.subagents.resume.validation import validate_resume_business_rules

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS resumes (
    id UUID PRIMARY KEY,
    full_name TEXT NOT NULL,
    email TEXT,
    phone TEXT,
    location TEXT,
    current_title TEXT,
    summary TEXT,
    years_experience DOUBLE PRECISION,
    skills JSONB NOT NULL DEFAULT '[]'::jsonb,
    work_experience JSONB NOT NULL DEFAULT '[]'::jsonb,
    education JSONB NOT NULL DEFAULT '[]'::jsonb,
    source_file_name TEXT,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
)
"""
_CREATE_UPDATED_AT_INDEX = """
CREATE INDEX IF NOT EXISTS resumes_updated_at_idx ON resumes (updated_at DESC)
"""
_JSON_FIELDS = {"skills", "work_experience", "education"}
_UPDATABLE_FIELDS = (
    "full_name",
    "email",
    "phone",
    "location",
    "current_title",
    "summary",
    "years_experience",
    "skills",
    "work_experience",
    "education",
    "source_file_name",
)


def _to_columns(values: dict[str, Any]) -> dict[str, Any]:
    return {
        key: Jsonb(value if value is not None else []) if key in _JSON_FIELDS else value
        for key, value in values.items()
    }


def _from_row(row: dict[str, Any]) -> ResumeRecord:
    return ResumeRecord.model_validate({**row, "id": str(row["id"])})


def _like_pattern(value: str) -> str:
    escaped = value.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return f"%{escaped}%"


class PostgresResumeStore:
    """Thread-safe per-operation PostgreSQL store for resumes."""

    def __init__(self, dsn: str):
        self.dsn = dsn
        self._schema_initialized = False
        self._schema_lock = threading.Lock()

    def _ensure_schema(self) -> None:
        if self._schema_initialized:
            return
        with self._schema_lock:
            if self._schema_initialized:
                return
            with psycopg.connect(self.dsn) as connection:
                connection.execute(_CREATE_TABLE)
                connection.execute(_CREATE_UPDATED_AT_INDEX)
            self._schema_initialized = True

    @contextmanager
    def _connection(self) -> Iterator[Connection[dict[str, Any]]]:
        self._ensure_schema()
        with psycopg.connect(self.dsn, row_factory=dict_row) as connection:
            yield connection

    def create(self, resume: ResumeCreate) -> ResumeRecord:
        validation_errors = validate_resume_business_rules(resume)
        if validation_errors:
            raise ValueError("; ".join(validation_errors))
        resume_id = uuid.uuid4()
        values = _to_columns(resume.model_dump(mode="json"))
        with self._connection() as connection:
            row = connection.execute(
                """
                INSERT INTO resumes (
                    id, full_name, email, phone, location, current_title, summary,
                    years_experience, skills, work_experience, education, source_file_name,
                    created_at, updated_at
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                )
                RETURNING *
                """,
                (
                    resume_id,
                    values["full_name"],
                    values["email"],
                    values["phone"],
                    values["location"],
                    values["current_title"],
                    values["summary"],
                    values["years_experience"],
                    values["skills"],
                    values["work_experience"],
                    values["education"],
                    values["source_file_name"],
                ),
            ).fetchone()
        return _from_row(row)

    def get(self, resume_id: str) -> ResumeRecord | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM resumes WHERE id = %s", (resume_id,)).fetchone()
        return _from_row(row) if row else None

    def search(
        self,
        *,
        query: str = "",
        skills: list[str] | None = None,
        limit: int = 50,
    ) -> list[ResumeRecord]:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")

        clauses: list[str] = []
        parameters: list[Any] = []
        if query.strip():
            like = _like_pattern(query.strip())
            clauses.append(
                "(full_name ILIKE %s ESCAPE '!' OR email ILIKE %s ESCAPE '!' "
                "OR current_title ILIKE %s ESCAPE '!' OR summary ILIKE %s ESCAPE '!')"
            )
            parameters.extend([like] * 4)
        requested_skills = [skill.strip().casefold() for skill in skills or [] if skill.strip()]
        if len(requested_skills) > 20:
            raise ValueError("A maximum of 20 skills can be searched at once")
        for skill in requested_skills:
            clauses.append(
                "EXISTS (SELECT 1 FROM jsonb_array_elements_text(resumes.skills) "
                "AS skill_item(skill) WHERE lower(skill) = %s)"
            )
            parameters.append(skill)
        where_clause = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connection() as connection:
            rows = connection.execute(
                f"SELECT * FROM resumes {where_clause} ORDER BY updated_at DESC LIMIT %s",
                [*parameters, limit],
            ).fetchall()
        return [_from_row(row) for row in rows]

    def update(self, resume_id: str, updates: ResumeUpdate) -> ResumeRecord:
        changed_fields = [field for field in _UPDATABLE_FIELDS if field in updates.model_fields_set]
        if not changed_fields:
            raise ValueError("At least one resume field must be provided for update")

        values = _to_columns(updates.model_dump(mode="json", exclude_unset=True))
        assignments = ", ".join(f"{key} = %s" for key in values)
        with self._connection() as connection:
            current_row = connection.execute(
                "SELECT * FROM resumes WHERE id = %s FOR UPDATE", (resume_id,)
            ).fetchone()
            if current_row is None:
                raise LookupError(f"Resume not found: {resume_id}")
            current = _from_row(current_row)
            candidate = ResumeCreate.model_validate(
                {
                    **current.model_dump(
                        mode="json",
                        include=set(ResumeCreate.model_fields),
                    ),
                    **updates.model_dump(mode="json", exclude_unset=True),
                }
            )
            validation_errors = validate_resume_business_rules(candidate)
            if validation_errors:
                raise ValueError("; ".join(validation_errors))
            row = connection.execute(
                f"UPDATE resumes SET {assignments}, updated_at = CURRENT_TIMESTAMP "
                "WHERE id = %s RETURNING *",
                [*values.values(), resume_id],
            ).fetchone()
        if row is None:
            raise LookupError(f"Resume not found: {resume_id}")
        return _from_row(row)

    def delete(self, resume_id: str) -> None:
        with self._connection() as connection:
            cursor = connection.execute("DELETE FROM resumes WHERE id = %s", (resume_id,))
        if cursor.rowcount == 0:
            raise LookupError(f"Resume not found: {resume_id}")
