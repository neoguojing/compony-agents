# 开发、运行与测试

本文是开发操作指南：配置、启动方式、AG-UI smoke test 和验证命令。以下命令均从仓库根目录运行。项目组件关系见[系统架构](./architecture.md)，新增业务见[新增业务 Subagent 指南](./add-business.md)。

## 环境准备

需要 Python 3.12+、[uv](https://docs.astral.sh/uv/)；Docker Engine 和 Compose v2 用于运行项目 LiteLLM 或全栈服务。模型请求还需要可访问的 Ollama/vLLM，或已配置凭据的云端 provider。

```bash
cp .env.example .env
make install
```

Makefile 使用 uv 管理仓库根目录下的 `.venv`。`make install` 会同步锁定的开发依赖；`make run`、`make test` 等目标会自动确保依赖已同步。不要提交 `.env`、密钥或简历文件。

### 配置说明

所有配置在 `src/compony_agents/settings.py` 的 `Settings` 中显式声明并有默认值；完整分类表、默认值和修改示例见[配置说明](./configuration.md)。`.env.example` 是按 8 类分组并逐项注释的配置模板：

```bash
cp .env.example .env   # 所有应用配置已有默认值，只需按需修改
```

主要分组：

| 分组 | 关键变量 | 默认值/说明 |
| --- | --- | --- |
| 模型接入 | `OPENAI_MODEL`、`OPENAI_BASE_URL`、`LITELLM_MASTER_KEY`、`MODEL_DISABLE_THINKING` | `qwen-27b` / `http://localhost:4000/v1` / 本地开发 key / `true` |
| API 服务 | `AGUI_API_KEY`、`AGUI_ALLOWED_ORIGINS` | 空（不鉴权）/ `http://localhost:4173` |
| Agent 运行 | `ENABLED_SUBAGENTS`、`AGENT_RECURSION_LIMIT` | `*` / `60` |
| 平台数据库 | `DATABASE_URL`、`POSTGRES_USER`、`POSTGRES_PASSWORD`、`POSTGRES_DB` | `agent_platform` 库 / `admin` / `123456` / `resumes` |
| 协议服务器与回调 | `PROTOCOL_SERVER_HOST/PORT`、`PROTOCOL_API_KEY`、`AGENT_PROTOCOL_URL`、`AGENT_WEBHOOK_URL` | `127.0.0.1` / `2024` / 空 / `http://localhost:2024` / `http://localhost:8000/api/webhooks/agent-run` |
| Resume 业务 | `RESUME_FILE_DIR`、`RESUME_MCP_URL`、`RESUME_DATABASE_URL`、`RESUME_MCP_HOST/PORT`、`RESUME_PROTOCOL_*`、`RESUME_WEBHOOK_URL` | `./data/resumes` / `http://localhost:4000/resume_mcp/mcp` / `resumes` 库 / `127.0.0.1:8002` / 协议端口 `2024` / 回调留空回退全局 |
| Compose / LiteLLM | `APP_PORT`、`LITELLM_PORT`、`OLLAMA_API_BASE`、`VLLM_API_BASE`、`LITELLM_BASE_URL`、`*_API_KEY` | 仅 Compose/LiteLLM 容器使用 |

配置读取优先级：`进程环境变量 > .env > settings.py 默认值`。代码中直接读取类型化字段：

```python
settings = get_settings()
settings.openai_model
settings.resume.file_dir      # Path("data/resumes")
settings.resume.mcp_url
settings.resume.protocol_url  # 已解析全局回退后的地址
```

本机 API 连接 LiteLLM 的默认地址是 `OPENAI_BASE_URL=http://localhost:4000/v1`；Compose 中 app/各业务协议服务器使用服务名访问 LiteLLM，配置由 `compose.yaml` 覆盖为容器网络地址。默认 LiteLLM model alias 是 `qwen-27b`，需确保 Ollama/vLLM 服务及 `config/litellm/config.yaml` 中的路由匹配。云端模型还需设置对应 provider key。

## 本机运行 API

本机源码运行需要 PostgreSQL 和 LiteLLM。Compose 的 PostgreSQL 端口只绑定宿主机 `127.0.0.1:5432`；如果不想启动全栈 Compose，可按下例单独启动一个 loopback-only 容器提供本机数据库：

```bash
docker run --name compony-agents-dev-postgres -d \
  -p 127.0.0.1:5432:5432 \
  -e POSTGRES_DB=resumes \
  -e POSTGRES_USER=admin \
  -e POSTGRES_PASSWORD=123456 \
  -v compony-agents-dev-postgres-data:/var/lib/postgresql/data \
  -v "$PWD/docker/postgres/init/01-create-agent-platform.sql:/docker-entrypoint-initdb.d/01-create-agent-platform.sql:ro" \
  postgres:17-alpine
```

等待 PostgreSQL 启动，并确认两个数据库都已创建：

```bash
docker exec compony-agents-dev-postgres pg_isready -U admin -d resumes
docker exec compony-agents-dev-postgres pg_isready -U admin -d agent_platform
```

两条命令都应返回 accepting connections，再启动 LiteLLM 和 API：

```bash
docker compose up -d --build litellm
make run
```

`pg_isready` 对两个数据库都返回 accepting connections 后再启动 API。初始化脚本和 `POSTGRES_USER=admin` 只对新建数据 volume 生效；旧 volume 保留首次初始化时的账号和密码。若要复用旧 volume，先将 `.env` 中 `POSTGRES_USER` 及两个 DSN 的用户名/密码改为该 volume 实际使用的凭据。以前的默认账号是 `resume`。旧 volume 尚无 `agent_platform` 时，可用原账号创建：

```bash
docker exec compony-agents-dev-postgres \
  psql -U resume -d resumes -c 'CREATE DATABASE agent_platform OWNER resume;'
```

若使用旧版 Compose volume，将命令中的 `docker exec compony-agents-dev-postgres` 替换为 `docker compose exec postgres`。只在确认 `agent_platform` 尚不存在时创建；自定义过用户名的数据库需替换为实际账号。若要保留旧版写入 `resumes` 的 checkpoint、Store 或任务数据，还需另行迁移这些平台表；简历记录仍留在 `resumes`。示例容器使用 loopback 端口和本地开发密码；不要将此密码用于共享或部署环境。容器停止/启动可使用 `docker stop compony-agents-dev-postgres` / `docker start compony-agents-dev-postgres`。

服务地址为 `http://localhost:8000`；另开终端检查服务和业务发现：

```bash
curl -fsS http://localhost:8000/healthz
curl -fsS http://localhost:8000/agents
```

`/healthz` 只确认 API 存活，不会验证模型或数据库。`DATABASE_URL` 默认启用 PostgreSQL checkpoint/store；仅在显式清空该变量时回退到进程内实现，重启后不保留。完整简历解析和检索还需要 MCP 网关（及可选的协议服务器），使用下节的全栈 Compose。

## 全栈简历流程

全栈 Compose 启动 Agent API（app）、每业务独立的 MCP 服务（如 resume-mcp）、每业务独立的 Agent Protocol server（如 resume-agent-server）、PostgreSQL 和 LiteLLM。首次创建 PostgreSQL volume 时，初始化脚本会创建 `agent_platform`；`POSTGRES_DB`（默认 `resumes`）承载简历业务数据。两个库使用同一 PostgreSQL 实例和凭据。旧版 Compose volume 不会自动执行初始化脚本，启动 app 前按本节前述说明补建 `agent_platform`；原有平台表不会自动迁移。`POSTGRES_PASSWORD` 默认是仅供本地开发的 `123456`；共享或部署环境必须设置强密码。默认简历输入目录是 `./data/resumes`，通过 `RESUME_HOST_FILE_DIR` 可更换。用户可直接 `POST /files` 上传 PDF（app 以可写方式挂载该目录），或把文件放入宿主机目录；resume-agent-server 以只读方式挂载同一目录。

```bash
docker compose config --quiet
docker compose up --build -d
docker compose ps
```

等待服务健康后验证 API：

```bash
curl -fsS http://localhost:8000/healthz
curl -fsS http://localhost:8000/agents
```

`/agent` 接受 AG-UI `RunAgentInput`，以 SSE 返回事件。以下请求可用于 smoke test；配置了 `AGUI_API_KEY` 时保留 Authorization header 并替换占位值，未配置时可删除该 header：

```bash
curl -N http://localhost:8000/agent \
  -H 'Accept: text/event-stream' \
  -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer <AGUI_API_KEY>' \
  --data '{
    "threadId": "local-thread-1",
    "runId": "local-run-1",
    "messages": [{"id": "user-1", "role": "user", "content": "今天的天气"}],
    "tools": [],
    "context": []
  }'
```

真实简历处理请求还需模型可用，并在 Agent 指令中传入已挂载目录下的 PDF 路径。服务职责和解析/检索数据流见[架构文档](./architecture.md)。

常用运维命令：

```bash
docker compose logs -f app resume-mcp resume-agent-server litellm
docker compose down
```

`docker compose down` 保留数据库 volume。`docker compose down -v` 会删除持久化数据，仅在确定需要清空本地数据时使用。Compose 的 PostgreSQL 只绑定宿主机 `127.0.0.1:5432`，不对外网开放。

### 调试主 Agent prompt

`main_agent.create_main_graph` 默认在所有自定义 middleware 之后追加
`LoggingMiddleware`（`src/compony_agents/middleware.py`），输出到标准输出（容器 `docker compose logs app`）：

- `before_model` / `abefore_model`：模型调用前打印消息数量与当前消息内容；
- `wrap_model_call` / `awrap_model_call`：打印实际发送给模型的完整 prompt（system prompt + messages + 工具名）；
- `after_model` / `aafter_model`：打印模型返回的消息内容与 `tool_calls`。

`LoggingMiddleware(max_content_chars=2000)` 可截断超长内容；该 middleware 仅用于调试，生产环境可按需移除。
`create_main_graph(middleware=[...])` 传入的自定义 middleware 仍会保留。

## 测试与构建

```bash
make check       # Ruff lint、格式检查、pytest
make test        # pytest
make lint        # Ruff lint 和格式检查
make build       # 构建 wheel 和 sdist
```

默认测试不依赖真实模型。PostgreSQL 集成测试通过 `RESUME_TEST_DATABASE_URL` 启用；未设置时相应测试会跳过。请使用独立测试数据库，不要指向有用数据的实例。

改动 Compose/Docker 配置后，至少运行：

```bash
docker compose config --quiet
make docker-build
```

CI 使用 `uv sync --locked`，并运行 Ruff、pytest 和 Python package build。依赖清单有变更时同步更新并提交 `uv.lock`；CI 不会自动修复锁文件不一致。

## 本机单独运行服务

一般开发使用本机 API 或全栈 Compose 即可。若需单独调试服务，可在准备好对应数据库和环境变量后运行：

```bash
make run-resume-mcp
make run-protocol-server   # 默认启动 resume 业务协议服务器（PROTOCOL_SERVER=resume_pdf_parse）
```

业务 MCP（如 `resume-mcp`）需要自己的库变量（如 `RESUME_DATABASE_URL`）；业务协议服务器（`make run-protocol-server PROTOCOL_SERVER=<server_module>` 等价于 `python -m compony_agents.protocol_server.servers.<server_module>`，每个业务一个独立进程）需要 `DATABASE_URL` 并依赖 LiteLLM/MCP endpoint。这些进程都不是本机 API 快速启动的必需项。
