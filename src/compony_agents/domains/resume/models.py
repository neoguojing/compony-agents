"""Resume extraction and persistence schemas."""

import re
from datetime import date, datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class WorkExperience(BaseModel):
    company: str = Field(min_length=1)
    title: str = Field(min_length=1)
    start_date: date | None = None
    end_date: date | None = None
    description: str | None = None

    @model_validator(mode="after")
    def validate_date_range(self) -> Self:
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date must not be earlier than start_date")
        return self


class Education(BaseModel):
    institution: str = Field(min_length=1)
    degree: str | None = None
    field_of_study: str | None = None
    graduation_date: date | None = None


class ResumeCreate(BaseModel):
    """Validated resume fields accepted from the parser and MCP create tool."""

    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=1, max_length=200)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=80)
    location: str | None = Field(default=None, max_length=200)
    current_title: str | None = Field(default=None, max_length=200)
    summary: str | None = None
    years_experience: float | None = Field(default=None, ge=0, le=80)
    skills: list[str] = Field(default_factory=list)
    work_experience: list[WorkExperience] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    source_file_name: str | None = Field(default=None, max_length=255)

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("full_name must not be blank")
        return normalized

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if normalized and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized):
            raise ValueError("email must be a valid email address")
        return normalized or None


class ResumeUpdate(BaseModel):
    """Partial resume update; only fields explicitly supplied are changed."""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=80)
    location: str | None = Field(default=None, max_length=200)
    current_title: str | None = Field(default=None, max_length=200)
    summary: str | None = None
    years_experience: float | None = Field(default=None, ge=0, le=80)
    skills: list[str] | None = None
    work_experience: list[WorkExperience] | None = None
    education: list[Education] | None = None
    source_file_name: str | None = Field(default=None, max_length=255)

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("full_name must not be null")
        normalized = value.strip()
        if not normalized:
            raise ValueError("full_name must not be blank")
        return normalized

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if normalized and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized):
            raise ValueError("email must be a valid email address")
        return normalized or None


class ResumeRecord(ResumeCreate):
    id: str
    created_at: datetime
    updated_at: datetime
