"""应用配置：所有配置项均有显式类型、默认值和注释。

取值优先级：进程环境变量 > ``.env`` 文件（默认仓库根目录） > 下方默认值。
字段名转大写即环境变量名（例如 ``resume_file_dir`` -> ``RESUME_FILE_DIR``）。
业务配置统一通过 :attr:`Settings.resume`（:class:`ResumeSettings`）读取。
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_RESUME_FILE_DIR = Path("data/resumes")


class ResumeSettings(BaseModel):
    """Resume 业务配置（环境变量 ``RESUME_*``），全部有可用默认值。"""

    model_config = ConfigDict(frozen=True)

    # 简历 PDF 读写目录：POST /files 上传落盘目录 + 解析允许根目录
    file_dir: Path = _DEFAULT_RESUME_FILE_DIR
    # 解析图访问 resume MCP 的网关地址（经 LiteLLM 代理）
    mcp_url: str = "http://localhost:4000/resume_mcp/mcp"
    # resume 业务库 DSN（仅 resume-mcp 进程读写）
    database_url: str = "postgresql://admin:123456@localhost:5432/resumes"
    # resume-mcp 独立进程监听地址/端口
    mcp_host: str = "127.0.0.1"
    mcp_port: int = 8002
    # Supervisor 访问 resume 协议服务器的地址（已解析全局回退）
    protocol_url: str = "http://localhost:2024"
    # 异步任务完成回调地址（已解析全局回退）
    webhook_url: str = "http://localhost:8000/api/webhooks/agent-run"
    # resume 协议服务器进程监听地址/端口
    protocol_server_host: str = "127.0.0.1"
    protocol_server_port: int = 2024


class Settings(BaseSettings):
    """平台与当前业务运行配置，按类别分组；所有字段有默认值。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ======================== 1. 模型接入（Agent -> LiteLLM） ========================
    # 模型别名，须在 config/litellm/config.yaml 中定义
    openai_model: str = "qwen-27b"
    # Agent 访问 LiteLLM 的 OpenAI 兼容地址
    openai_base_url: str = "http://localhost:4000/v1"
    # Agent 访问 LiteLLM 的 Bearer key，需与 LITELLM_MASTER_KEY 一致
    litellm_master_key: str = "local-dev-master-key-change-this"
    # true 关闭 qwen3 思考模式，避免带 tools 请求正文为空
    model_disable_thinking: bool = True

    # ======================== 2. API 服务（FastAPI / AG-UI） ========================
    # /agent 与 /files 的可选 Bearer token；留空不鉴权（共享环境必须设置）
    agui_api_key: str = ""
    # 允许的浏览器跨域来源，逗号分隔；"*" 允许全部
    agui_allowed_origins: str = "http://localhost:4173"

    # ======================== 3. Agent 运行与业务开关 ========================
    # 启用的业务 id（对应 subagents/<biz>），逗号分隔；* 表示全部
    enabled_subagents: str = "*"
    # 嵌套 subagent 共用 LangGraph 递归预算（LangGraph 默认 25 偏小）
    agent_recursion_limit: int = Field(default=60, gt=0)

    # ======================== 4. 平台数据库（agent_platform） ========================
    # 平台库 DSN：checkpoint、Store、protocol_threads / protocol_runs
    database_url: str = "postgresql://admin:123456@localhost:5432/agent_platform"

    # ======================== 5. Agent Protocol 与任务回调 ========================
    # 所有业务协议服务器默认监听地址（单业务可用 RESUME_PROTOCOL_SERVER_* 覆盖）
    protocol_server_host: str = "127.0.0.1"
    protocol_server_port: int = Field(default=2024, gt=0)
    # 协议服务器接口与回调鉴权 token；非空时要求 Authorization: Bearer <key>
    protocol_api_key: str = ""
    # Supervisor 连接异步 subagent 的默认协议地址
    agent_protocol_url: str = "http://localhost:2024"
    # 异步任务完成（success/error/cancelled）后协议服务器回调的默认地址
    agent_webhook_url: str = "http://localhost:8000/api/webhooks/agent-run"

    # ======================== 6. Resume 业务（环境变量 RESUME_*） ========================
    # 简历 PDF 读写目录：上传落盘 + 解析根目录；相对路径基于进程工作目录
    resume_file_dir: Path = _DEFAULT_RESUME_FILE_DIR
    # 解析图调用 resume MCP 的网关地址（经 LiteLLM MCP 代理）
    resume_mcp_url: str = "http://localhost:4000/resume_mcp/mcp"
    # resume 业务库 DSN（仅 resume-mcp 进程读写）
    resume_database_url: str = "postgresql://admin:123456@localhost:5432/resumes"
    # resume-mcp 独立进程监听地址/端口
    resume_mcp_host: str = "127.0.0.1"
    resume_mcp_port: int = Field(default=8002, gt=0)
    # Supervisor 访问 resume 协议服务器的地址；留空则使用 AGENT_PROTOCOL_URL
    resume_protocol_url: str = ""
    # resume 异步任务完成回调地址；留空则使用 AGENT_WEBHOOK_URL
    resume_webhook_url: str = ""
    # resume 协议服务器进程监听地址/端口
    resume_protocol_server_host: str = "127.0.0.1"
    resume_protocol_server_port: int = Field(default=2024, gt=0)

    @field_validator("resume_file_dir", mode="before")
    @classmethod
    def _default_resume_file_dir(cls, value: Any) -> Any:
        """空白的 RESUME_FILE_DIR 回退为默认目录，避免生成当前目录。"""
        if value is None or (isinstance(value, str) and not value.strip()):
            return _DEFAULT_RESUME_FILE_DIR
        return value

    @property
    def resume(self) -> ResumeSettings:
        """Resume 业务的完整配置（已处理全局协议/回调地址回退）。"""
        return ResumeSettings(
            file_dir=self.resume_file_dir,
            mcp_url=self.resume_mcp_url,
            database_url=self.resume_database_url,
            mcp_host=self.resume_mcp_host,
            mcp_port=self.resume_mcp_port,
            protocol_url=self.business_protocol_url("resume"),
            webhook_url=self.business_webhook_url("resume"),
            protocol_server_host=self.resume_protocol_server_host,
            protocol_server_port=self.resume_protocol_server_port,
        )

    def business_protocol_url(self, business_id: str) -> str:
        """业务协议地址：resume 用 ``RESUME_PROTOCOL_URL``，为空回退 ``AGENT_PROTOCOL_URL``。"""
        if business_id == "resume":
            return self.resume_protocol_url or self.agent_protocol_url
        return self.agent_protocol_url

    def business_webhook_url(self, business_id: str) -> str:
        """业务回调地址：resume 用 ``RESUME_WEBHOOK_URL``，为空回退 ``AGENT_WEBHOOK_URL``。"""
        if business_id == "resume":
            return self.resume_webhook_url or self.agent_webhook_url
        return self.agent_webhook_url

    def business_file_dir(self, business_id: str) -> Path:
        """业务文件目录：目前 resume 返回 ``RESUME_FILE_DIR``。"""
        if business_id == "resume":
            return self.resume_file_dir
        raise LookupError(f"No file directory configured for business {business_id!r}.")

    def protocol_server_bind(self, business_id: str) -> tuple[str, int]:
        """业务协议服务器监听地址/端口；单业务配置优先于全局默认。"""
        if business_id == "resume":
            return self.resume_protocol_server_host, self.resume_protocol_server_port
        return self.protocol_server_host, self.protocol_server_port


@lru_cache
def get_settings() -> Settings:
    """返回进程级配置单例（修改 .env 后需重启进程）。"""
    return Settings()
