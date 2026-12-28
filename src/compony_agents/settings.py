from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from pydantic import Field, PrivateAttr
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_ENV_FILE = ".env"


@lru_cache
def _dotenv_values_for(path: str) -> dict[str, str]:
    """Parsed env file for one path; a missing or unreadable file yields nothing."""
    try:
        values = dotenv_values(Path(path))
    except OSError:
        return {}
    return {
        key: value
        for key, value in values.items()
        if isinstance(key, str) and isinstance(value, str)
    }


def _env_file_paths(requested: object, configured: object) -> tuple[str, ...]:
    """Effective env files of a Settings instance, honouring ``_env_file=None``."""
    if requested is None:
        return ()
    source = configured if requested is ... else requested
    if source is None:
        return ()
    if isinstance(source, (str, Path)):
        return (str(source),)
    if isinstance(source, (list, tuple)):
        return tuple(str(item) for item in source)
    return ()


class BusinessConfig:
    """Per-business runtime config resolved from the ``<BIZ>_<KEY>`` env convention.

    Business-specific values (MCP URL, DSN, file dir, protocol endpoint, ...) stay out
    of typed ``Settings`` fields: adding a business never edits platform settings.
    Precedence: ``os.environ`` > the Settings env file > caller default. A key present
    with an empty value is returned as ``""`` rather than falling back to the default.
    """

    __slots__ = ("prefix", "env_files")

    def __init__(self, business_id: str, env_files: tuple[str, ...] = (_DEFAULT_ENV_FILE,)) -> None:
        self.prefix = f"{business_id.upper()}_"
        self.env_files = env_files

    def lookup(self, key: str) -> str | None:
        """The configured value, or ``None`` when this key is genuinely absent."""
        name = f"{self.prefix}{key.upper()}"
        if name in os.environ:
            return os.environ[name]
        for path in self.env_files:
            values = _dotenv_values_for(path)
            if name in values:
                return values[name]
        return None

    def get(self, key: str, default: str = "") -> str:
        found = self.lookup(key)
        return default if found is None else found

    def get_path(self, key: str, default: Path | None = None) -> Path | None:
        raw = self.get(key)
        return Path(raw) if raw else default


class Settings(BaseSettings):
    """Application runtime settings; container and provider settings live elsewhere."""

    model_config = SettingsConfigDict(
        env_file=_DEFAULT_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # pydantic-settings consumes ``_env_file`` without recording it on the instance;
    # store the effective paths so BusinessConfig reads the same env file and tests
    # using Settings(_env_file=None) stay hermetic.
    _env_files: tuple[str, ...] = PrivateAttr(default=())

    def __init__(self, **values: Any) -> None:
        requested = values.get("_env_file", ...)
        super().__init__(**values)
        object.__setattr__(
            self,
            "_env_files",
            _env_file_paths(requested, self.model_config["env_file"]),
        )

    # Model gateway
    openai_model: str = "qwen-27b"
    openai_base_url: str = "http://localhost:4000/v1"
    litellm_master_key: str = "local-dev-master-key-change-this"
    # Ollama qwen3 thinking mode empties content for tool-calling requests; when True,
    # ChatOpenAI sends extra_body={"think": False} explicitly.
    model_disable_thinking: bool = True

    # API authentication
    agui_api_key: str = ""
    agui_allowed_origins: str = "*"

    # Comma-separated business ids to enable; "*" enables all registered businesses.
    # Business-specific config lives in the <BIZ>_<KEY> env namespace (BusinessConfig).
    enabled_subagents: str = "*"

    # Agent platform persistence
    database_url: str = "postgresql://admin:123456@localhost:5432/agent_platform"

    # Agent Protocol server: each instance hosts one async subagent graph_id.
    protocol_graph_id: str = ""
    protocol_server_host: str = "127.0.0.1"
    protocol_server_port: int = Field(default=2024, gt=0)
    protocol_api_key: str = ""
    # Supervisor-side default endpoint; per-business override is <BIZ>_PROTOCOL_URL.
    agent_protocol_url: str = "http://localhost:2024"

    # DeepAgents supervisors run nested graphs in one recursion budget (default 25).
    agent_recursion_limit: int = Field(default=60, gt=0)

    def business(self, business_id: str) -> BusinessConfig:
        """Accessor for this business's ``<BIZ>_<KEY>`` env entries."""
        return BusinessConfig(business_id, self._env_files)

    def business_protocol_url(self, business_id: str) -> str:
        """Protocol endpoint for one business: ``<BIZ>_PROTOCOL_URL`` > ``AGENT_PROTOCOL_URL``."""
        return self.business(business_id).get("protocol_url") or self.agent_protocol_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
