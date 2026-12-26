from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_PACKAGE_ROOT = Path(__file__).resolve().parent

# 本地开发 PostgreSQL 默认 DSN(可被环境变量覆盖)。同一实例、两个逻辑库:
# agent_platform 存平台态(checkpoint/Store),resumes 只存简历业务数据。


class Settings(BaseSettings):
    """Application runtime settings; container and provider settings are configured separately."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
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
    agui_agent_domain: str = "resume"
    agui_api_key: str = ""
    agui_allowed_origins: str = "*"

    # Business subagents: code + prompt + skills + MCP declarations live together
    agent_config_dir: Path = _PACKAGE_ROOT / "subagents"
    agent_memory_dir: Path = Path(".agent-memory")
    # Comma-separated business ids to enable; "*" enables all registered businesses
    enabled_subagents: str = "*"

    # Resume-domain services and data
    resume_mcp_url: str = "http://localhost:4000/resume_mcp/mcp"
    resume_database_url: str = "postgresql://admin:123456@localhost:5432/resumes"
    resume_file_dir: Path | None = None

    # Agent platform persistence
    database_url: str = "postgresql://admin:123456@localhost:5432/agent_platform"

    # Agent Protocol server (deepagents AsyncSubAgent backend).
    # Each business runs one protocol server instance; the supervisor connects via
    # agent_protocol_url. PROTOCOL_BUSINESS selects which business's graphs load.
    protocol_business: str = "resume"
    protocol_server_host: str = "127.0.0.1"
    protocol_server_port: int = Field(default=2024, gt=0)
    protocol_api_key: str = ""
    agent_protocol_url: str = "http://localhost:2024"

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


@lru_cache
def get_settings() -> Settings:
    return Settings()
