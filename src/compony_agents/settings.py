from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from pydantic import Field, PrivateAttr
from pydantic_settings import BaseSettings, SettingsConfigDict

_PACKAGE_ROOT = Path(__file__).resolve().parent

# 本地开发 PostgreSQL 默认 DSN(可被环境变量覆盖)。同一实例、两个逻辑库:
# agent_platform 存平台态(checkpoint/Store),业务库(如 resumes)只存业务数据。


@lru_cache
def _dotenv_values_for(path: str) -> dict[str, str]:
    """Parsed env file for one path; a missing or unreadable file yields nothing."""
    try:
        return {
            key: value
            for key, value in dotenv_values(Path(path)).items()
            if isinstance(key, str) and isinstance(value, str)
        }
    except OSError:
        return {}


def _env_file_paths(requested: object, configured: object) -> tuple[str, ...]:
    """Effective env files of a Settings instance, honouring ``_env_file=None``."""
    if requested is None:
        return ()  # caller opted out of the env file entirely (tests do this)
    source = requested if requested is not ... else configured
    if source is None:
        return ()
    if isinstance(source, (str, Path)):
        return (str(source),)
    if isinstance(source, (list, tuple)):
        return tuple(str(item) for item in source)
    return ()


class BusinessConfig:
    """Per-business runtime config resolved from the ``<BIZ>_<KEY>`` env convention.

    Business-specific values (MCP URL, DSN, file dir, protocol endpoint, ...)
    deliberately do NOT become typed ``Settings`` fields: adding a business never edits
    platform settings. Precedence per key: ``os.environ`` > the project env file the
    owning ``Settings`` uses > the caller's default.

    "Present" is what counts, not "truthy": ``RESUME_MCP_URL=`` clears the value rather
    than silently restoring the in-business default. A deployment that blanks a variable
    means it, and a readiness check that can never fail is worse than no check.
    """

    __slots__ = ("business_id", "prefix", "env_files")

    def __init__(self, business_id: str, env_files: tuple[str, ...] = (".env",)) -> None:
        self.business_id = business_id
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

    def is_configured(self, key: str) -> bool:
        return bool(self.lookup(key))

    def get(self, key: str, default: str = "") -> str:
        found = self.lookup(key)
        return default if found is None else found

    def get_path(self, key: str, default: Path | None = None) -> Path | None:
        raw = self.get(key)
        return Path(raw) if raw else default

    def get_int(self, key: str, default: int) -> int:
        raw = self.get(key)
        if not raw:
            return default
        try:
            return int(raw)
        except ValueError as error:
            raise ValueError(
                f"{self.prefix}{key.upper()}={raw!r} is not an integer port/number."
            ) from error

    def get_bool(self, key: str, default: bool = False) -> bool:
        found = self.lookup(key)
        if found is None:
            return default
        raw = found.strip().lower()
        if not raw:
            return False
        return raw not in {"0", "false", "no", "off"}


class Settings(BaseSettings):
    """Application runtime settings; container and provider settings are configured separately."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # pydantic-settings consumes ``_env_file`` without recording it on the instance, but
    # BusinessConfig must read the *same* env file the typed fields came from — otherwise
    # Settings(_env_file=None) leaks the developer's local .env into the business
    # namespace and no test is hermetic.
    _env_files: tuple[str, ...] = PrivateAttr((".env",))

    def __init__(self, **values: Any) -> None:
        requested = values.get("_env_file", ...)
        super().__init__(**values)
        object.__setattr__(
            self,
            "_env_files",
            _env_file_paths(requested, self.model_config.get("env_file")),
        )

    # Model gateway
    openai_model: str = "qwen-27b"
    openai_base_url: str = "http://localhost:4000/v1"
    litellm_master_key: str = "local-dev-master-key-change-this"
    # Ollama qwen3 thinking mode 在带 tools 的请求下会把全部输出写进
    # reasoning_content，正文 content 为空，AG-UI 因此拿不到任何文本。
    # 置 True 时 ChatOpenAI 以 extra_body={"think": False} 显式关闭思考。
    model_disable_thinking: bool = True

    # API authentication and domain selection
    # Preferred domain for the supervisor's "start here" hint. Empty = no preference:
    # with several businesses enabled, routing happens on each business's DESCRIPTION
    # rather than favouring one. Set it to pin a domain (single-business deploys, or a
    # front door that should default to one business).
    agui_agent_domain: str = ""
    agui_api_key: str = ""
    agui_allowed_origins: str = "*"

    # Business subagents: code + prompt + skills + MCP declarations live together
    agent_config_dir: Path = _PACKAGE_ROOT / "subagents"
    agent_memory_dir: Path = Path(".agent-memory")
    # Comma-separated business ids to enable; "*" enables all registered businesses
    enabled_subagents: str = "*"

    # (Business-specific config lives in the <BIZ>_<KEY> env namespace;
    #  see BusinessConfig / Settings.business() — not as fields here.)

    # Agent platform persistence
    database_url: str = "postgresql://admin:123456@localhost:5432/agent_platform"

    # Agent Protocol server (deepagents AsyncSubAgent backend).
    # One instance can host one business (isolated deployment) or several
    # (multi-tenant): PROTOCOL_BUSINESSES selects which graphs load.
    # protocol_businesses: comma-separated ids or "*"; supersedes the
    # deprecated single-value PROTOCOL_BUSINESS.
    protocol_businesses: str = ""
    protocol_business: str = "resume"  # deprecated; kept for single-biz deploys
    protocol_server_host: str = "127.0.0.1"
    protocol_server_port: int = Field(default=2024, gt=0)
    protocol_api_key: str = ""
    # Supervisor-side endpoints, resolved per business via business_protocol_url():
    # <BIZ>_PROTOCOL_URL > PROTOCOL_SHARED_URL > AGENT_PROTOCOL_URL.
    agent_protocol_url: str = "http://localhost:2024"
    protocol_shared_url: str = ""

    # Sub-agent tool call limits (ToolCallLimitMiddleware) — guard against runaway loops.
    # Global caps apply across all tools; per-tool caps override for the queue/delegation tools.
    subagent_tool_thread_limit: int = Field(default=20, ge=0)
    subagent_tool_run_limit: int = Field(default=10, ge=0)
    start_async_task_run_limit: int = Field(default=3, ge=0)
    task_delegate_run_limit: int = Field(default=5, ge=0)
    mcp_tool_run_limit: int = Field(default=3, ge=0)
    # DeepAgents supervisors run nested domain graphs in one recursion budget; the
    # LangGraph default (25) is too small for sync delegation + async tools.
    agent_recursion_limit: int = Field(default=60, gt=0)

    # -- business namespace ------------------------------------------------

    def business(self, business_id: str) -> BusinessConfig:
        """Typed accessor for this business's ``<BIZ>_<KEY>`` env entries.

        Carries this instance's env-file choice, so ``Settings(_env_file=None)`` means
        "environment only" for the business namespace as well as the typed fields —
        otherwise a developer's local ``.env`` leaks into every contract test.
        """
        return BusinessConfig(business_id, self._env_files)

    def business_protocol_url(self, business_id: str) -> str:
        """Agent Protocol endpoint for one business.

        Resolution order: ``<BIZ>_PROTOCOL_URL`` (isolated per-business
        servers) > ``PROTOCOL_SHARED_URL`` (one multi-tenant server) >
        ``AGENT_PROTOCOL_URL`` (global default, backward compatible).
        """
        return (
            self.business(business_id).get("protocol_url")
            or self.protocol_shared_url
            or self.agent_protocol_url
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
