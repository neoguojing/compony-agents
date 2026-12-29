# 配置说明

所有配置都在 `src/compony_agents/settings.py` 的 `Settings` 中显式声明，**每项都有类型、默认值和注释**，无需猜测环境变量名。

## 读取方式与优先级

```text
进程环境变量 > 仓库根目录 .env 文件 > settings.py 默认值
```

- 环境变量名 = 字段名转大写，例如 `settings.resume_file_dir` ↔ `RESUME_FILE_DIR`。
- `.env.example` 是配置模板，已按类别拆分为带注释的 8 组；`cp .env.example .env` 后按需修改即可。
- `get_settings()` 是进程级缓存单例，修改 `.env` 后需重启进程生效。

```python
from compony_agents.settings import get_settings

settings = get_settings()
print(settings.openai_model)          # 平台/模型配置
print(settings.resume.file_dir)       # Resume 业务配置（已解析默认值）
print(settings.resume.mcp_url)
```

## 配置分类与默认值

### 1. 模型接入（Agent → LiteLLM）

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `OPENAI_MODEL` | `qwen-27b` | 模型别名，须在 `config/litellm/config.yaml` 中定义 |
| `OPENAI_BASE_URL` | `http://localhost:4000/v1` | Agent 访问 LiteLLM 的 OpenAI 兼容地址 |
| `LITELLM_MASTER_KEY` | `local-dev-master-key-change-this` | Agent ↔ LiteLLM Bearer key |
| `MODEL_DISABLE_THINKING` | `true` | 关闭 qwen3 思考模式，避免带 tools 请求正文为空 |

### 2. API 服务（FastAPI / AG-UI）

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `AGUI_API_KEY` | 空 | `/agent`、`/files` 的可选 Bearer token；留空不鉴权 |
| `AGUI_ALLOWED_ORIGINS` | `http://localhost:4173` | 浏览器 CORS 允许来源，逗号分隔，`*` 全放行 |

### 3. Agent 运行与业务开关

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `ENABLED_SUBAGENTS` | `*` | 启用业务 id（`resume` 或 `resume,talent`）；`*` 全部启用 |
| `AGENT_RECURSION_LIMIT` | `60` | 嵌套 subagent 共用 LangGraph 递归预算 |

### 4. 平台数据库

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql://admin:123456@localhost:5432/agent_platform` | 平台库：checkpoint / Store / `protocol_threads` / `protocol_runs` |
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | `resumes` / `admin` / `123456` | 仅 Compose PostgreSQL 初始化用；需与 DSN 账号一致 |

### 5. Agent Protocol 与任务回调

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `PROTOCOL_SERVER_HOST` | `127.0.0.1` | 协议服务器默认监听地址（单业务可覆盖） |
| `PROTOCOL_SERVER_PORT` | `2024` | 协议服务器默认监听端口 |
| `PROTOCOL_API_KEY` | 空 | 协议服务器接口与回调的 Bearer token；非空时校验 |
| `AGENT_PROTOCOL_URL` | `http://localhost:2024` | Supervisor 访问异步 subagent 的默认地址 |
| `AGENT_WEBHOOK_URL` | `http://localhost:8000/api/webhooks/agent-run` | 异步任务终态回调默认地址 |

### 6. Resume 业务（`settings.resume.*`）

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `RESUME_FILE_DIR` | `./data/resumes` | PDF 上传落盘与解析允许根目录；相对启动进程工作目录 |
| `RESUME_MCP_URL` | `http://localhost:4000/resume_mcp/mcp` | 解析图访问 resume MCP 的网关地址 |
| `RESUME_DATABASE_URL` | `postgresql://admin:123456@localhost:5432/resumes` | resume 业务库 DSN（仅 resume-mcp 读写） |
| `RESUME_MCP_HOST` | `127.0.0.1` | resume-mcp 独立进程监听地址 |
| `RESUME_MCP_PORT` | `8002` | resume-mcp 独立进程端口 |
| `RESUME_PROTOCOL_SERVER_HOST` | `127.0.0.1` | resume 协议服务器监听地址 |
| `RESUME_PROTOCOL_SERVER_PORT` | `2024` | resume 协议服务器端口 |
| `RESUME_PROTOCOL_URL` | 空（回退 `AGENT_PROTOCOL_URL`，即 `http://localhost:2024`） | Supervisor 访问 resume 协议服务器地址 |
| `RESUME_WEBHOOK_URL` | 空（回退 `AGENT_WEBHOOK_URL`，即 `http://localhost:8000/api/webhooks/agent-run`） | resume 任务完成回调地址 |
| `RESUME_HOST_FILE_DIR` | `./data/resumes` | Compose 专用：宿主机简历目录挂载 |
| `RESUME_PROTOCOL_PORT` | `2024` | Compose 专用：宿主机映射的 resume 协议端口 |

访问示例：

```python
settings = get_settings()
settings.resume.file_dir          # Path('data/resumes')
settings.resume.mcp_url
settings.resume.database_url
settings.resume.mcp_host, settings.resume.mcp_port
settings.resume.protocol_url       # 已解析全局回退后的最终地址
settings.resume.webhook_url
settings.resume.protocol_server_host, settings.resume.protocol_server_port
```

### 7. Compose 与 LiteLLM 容器

这些变量不由 Python `Settings` 读取，而是 `compose.yaml` / LiteLLM 容器使用：

- Compose 端口：`APP_PORT=8000`、`LITELLM_PORT=4000`
- Compose 内部模型地址：`LITELLM_BASE_URL=http://litellm:4000/v1`
- 宿主机模型服务：`OLLAMA_API_BASE=http://host.docker.internal:11434`、`VLLM_API_BASE=http://host.docker.internal:8100/v1`
- LiteLLM 上游凭据：`OPENAI_API_KEY`、`OPENROUTER_API_KEY`、`GEMINI_API_KEY`、`GROQ_API_KEY`、`VLLM_API_KEY`
- LiteLLM 代理与离线：`HF_HUB_OFFLINE`、`TRANSFORMERS_OFFLINE`、`LITELLM_HTTP_PROXY`、`LITELLM_HTTPS_PROXY`、`LITELLM_NO_PROXY`
- 镜像覆盖：`PYTHON_BASE_IMAGE`、`LITELLM_IMAGE`、`POSTGRES_IMAGE`

## 常见配置示例

### 修改简历上传目录

```bash
# 方式 1：写入 .env（重启进程生效）
RESUME_FILE_DIR=/data/resumes

# 方式 2：仅本次运行覆盖
RESUME_FILE_DIR=/data/resumes make run
```

Compose 中同时设置容器内路径并确保 `app` 挂载可写：

```yaml
app:
  environment:
    RESUME_FILE_DIR: /var/lib/compony-agents/resumes
  volumes:
    - ${RESUME_HOST_FILE_DIR:-./data/resumes}:/var/lib/compony-agents/resumes
```

### 修改业务/协议端口

```bash
RESUME_PROTOCOL_SERVER_PORT=2025
RESUME_PROTOCOL_URL=http://localhost:2025
```

### 启用鉴权

```bash
AGUI_API_KEY=change-me
PROTOCOL_API_KEY=change-me-too
```
