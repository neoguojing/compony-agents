"""Resume business runtime config: env namespace + in-business defaults.

All business-specific values resolve through the ``RESUME_<KEY>`` env
convention (``Settings.business("resume")``); the defaults below used to
live in the platform ``Settings`` class and now belong to the business.
"""

from pathlib import Path

NAME = "resume"

# Local-development fallbacks; deployments override via env / .env.
DEFAULTS = {
    "mcp_url": "http://localhost:4000/resume_mcp/mcp",
    "database_url": "postgresql://admin:123456@localhost:5432/resumes",
}


def mcp_url(settings: object, default: str | None = None) -> str:
    business = settings.business(NAME)  # type: ignore[attr-defined]
    return business.get("mcp_url", DEFAULTS["mcp_url"] if default is None else default)


def database_url(settings: object, default: str | None = None) -> str:
    business = settings.business(NAME)  # type: ignore[attr-defined]
    return business.get("database_url", DEFAULTS["database_url"] if default is None else default)


def file_dir(settings: object) -> Path | None:
    return settings.business(NAME).get_path("file_dir")  # type: ignore[attr-defined]
