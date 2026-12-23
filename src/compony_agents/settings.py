from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    openai_api_key: str = ""
    openai_model: str = "qwen-27b"
    openai_base_url: str = "http://localhost:4000/v1"
    litellm_master_key: str = "local-dev-master-key-change-this"
    agui_agent_domain: str = "customer_support"
    agui_api_key: str = ""
    agui_allowed_origins: str = "http://localhost:3000"
    agent_config_dir: Path = Path("agents/domains")
    agent_memory_dir: Path = Path("agents/memory")
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
