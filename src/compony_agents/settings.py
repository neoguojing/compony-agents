from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_PACKAGE_CONFIG_DIR = Path(__file__).resolve().parent / "config"

# 本地开发 PostgreSQL 默认 DSN(可被环境变量覆盖)。同一实例、两个逻辑库:
# compony_agents 存平台态(checkpoint/Store/agent_tasks),resumes 只存简历业务数据。
_DEFAULT_DEV_DATABASE_URL = "postgresql://resume:123456@localhost:5432/compony_agents"
_DEFAULT_DEV_RESUME_DATABASE_URL = "postgresql://resume:123456@localhost:5432/resumes"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    openai_api_key: str = ""
    openai_model: str = "qwen-27b"
    openai_base_url: str = "http://localhost:4000/v1"
    litellm_master_key: str = "local-dev-master-key-change-this"
    agui_agent_domain: str = "resume"
    agui_api_key: str = ""
    agui_allowed_origins: str = "http://localhost:3000"
    agent_config_dir: Path = _PACKAGE_CONFIG_DIR / "domains"
    agent_memory_dir: Path = Path(".agent-memory")
    module_config_dir: Path = _PACKAGE_CONFIG_DIR / "modules"
    enabled_modules: str = "*"
    mcp_config_path: Path = _PACKAGE_CONFIG_DIR / "mcp" / "servers.toml"
    resume_mcp_url: str = "http://localhost:4000/resume_mcp/mcp"
    resume_database_url: str = _DEFAULT_DEV_RESUME_DATABASE_URL
    resume_file_dir: Path | None = None
    database_url: str = _DEFAULT_DEV_DATABASE_URL
    async_task_poll_seconds: float = 1.0
    async_task_lease_seconds: int = 120
    async_task_max_attempts: int = 3
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
