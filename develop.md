# 开发、运行与测试

本文是开发操作指南：配置、启动方式、AG-UI smoke test 和验证命令。以下命令均从仓库根目录运行。项目组件关系见[系统架构](./docs/architecture.md)，新增业务领域见[新增 Domain 指南](./docs/adding-domain.md)。

## 环境准备

需要 Python 3.11+、[uv](https://docs.astral.sh/uv/)；Docker Engine 和 Compose v2 用于运行项目 LiteLLM 或全栈服务。模型请求还需要可访问的 Ollama/vLLM，或已配置凭据的云端 provider。

```bash
cp .env.example .env
make install
```

Makefile 使用 uv 管理仓库根目录下的 `.venv`。`make install` 会同步锁定的开发依赖；`make run`、`make test` 等目标会自动确保依赖已同步。不要提交 `.env`、密钥或简历文件。

<<<<<<< HEAD
### 常用配置
=======
| 变量 | 必需性 | 默认值/说明 |
| --- | --- | --- |
| `OPENAI_API_KEY` | 当前未使用 | 示例 LiteLLM 模型列表未定义 OpenAI 上游模型；新增该 provider 路由时再配置。 |
| `LITELLM_MASTER_KEY` | 必需，建议修改 | LiteLLM Proxy 的访问密钥；应用作为 LiteLLM client 时也使用此值。两处必须一致。不要设置弱密钥豁免变量。 |
| `OPENAI_MODEL` | 可选 | 默认 `qwen-27b`；必须与 `config/litellm/config.yaml` 中的 `model_name` 相符。 |
| `OPENAI_BASE_URL` | 本机源码运行使用 | 默认 `http://localhost:4000/v1`，供主机上的应用连接本机 LiteLLM。 |
| `LITELLM_BASE_URL` | Compose 应用使用 | 默认 `http://litellm:4000/v1`，这是 Compose 网络内的 LiteLLM 地址，不要改成容器内的 `localhost`。 |
| `OLLAMA_API_BASE` | 默认 `http://host.docker.internal:11434` | 容器中的 LiteLLM 访问宿主机 Ollama 的地址。宿主机服务不能写成 `127.0.0.1`。 |
| `VLLM_API_BASE` | 默认 `http://host.docker.internal:8100/v1` | 容器中的 LiteLLM 访问宿主机 vLLM 的 OpenAI-compatible API 地址。 |
| `VLLM_API_KEY` | 可选 | 默认 `EMPTY`，适用于未启用鉴权的 vLLM；启用鉴权后填真实 key。 |
| `OPENROUTER_API_KEY` / `GEMINI_API_KEY` / `GROQ_API_KEY` | 可选 | 分别供 `openrouter-free`、`gemini`、`groq` 模型别名使用。 |
| `HF_HUB_OFFLINE` / `TRANSFORMERS_OFFLINE` | 可选 | 默认 `1`，沿用本地模型离线运行设置。 |
| `LITELLM_HTTP_PROXY` / `LITELLM_HTTPS_PROXY` | 可选 | LiteLLM 容器访问外网所用代理。代理运行在宿主机时写 `http://host.docker.internal:<port>`，不能写 `127.0.0.1`。使用独立变量以避免误传主机 shell 中指向 `127.0.0.1` 的代理设置。 |
| `LITELLM_NO_PROXY` | 可选 | 默认包含 `host.docker.internal`、本地服务名和 RFC1918 子网，确保访问 Ollama/vLLM 时不走外网代理。 |
| `AGUI_AGENT_DOMAIN` | 可选 | 默认 `resume`；必须对应包内 `config/domains/<domain>/agent.md`，作为主 Agent 的优先领域提示，不限制其他领域委派。 |
| `AGUI_API_KEY` | 本地可选，部署建议配置 | 设置后 `/agent` 需要 `Authorization: Bearer <key>`。该 key 与 LiteLLM key 用途不同。 |
| `AGUI_ALLOWED_ORIGINS` | 浏览器直连时配置 | 允许访问 Agent API 的网页 origin，多个值以逗号分隔；默认 `http://localhost:3000`。 |
| `APP_PORT` / `LITELLM_PORT` | 可选 | 宿主机端口，默认分别为 `8000`、`4000`。 |
| `PYTHON_BASE_IMAGE` | 可选 | `app` 和 `resume-mcp` 的 Python 基础镜像；默认用 AWS Public ECR 的 Docker Official Python 镜像，避免某些 Linux 主机访问 Docker Hub IPv6 超时。可按环境替换为可达的内部镜像。 |
| `LITELLM_IMAGE` | 可选 | LiteLLM 基础镜像，默认 `ghcr.io/berriai/litellm:main-latest`。 |
| `AGENT_CONFIG_DIR` | 可选 | 默认使用 Python 包内的 `config/domains/`；仅在需要覆盖领域 Agent 配置时设置自定义目录。 |
| `AGENT_MEMORY_DIR` | 可选 | 本机默认 `.agent-memory/`；Compose 设置为 `/var/lib/compony-agents/memory` 并挂载命名 volume。memory 数据不会放进安装包。 |
| `MCP_CONFIG_PATH` | 可选 | 默认使用 Python 包内的 `config/mcp/servers.toml`；仅在需要覆盖 MCP server 定义时设置。 |
| `RESUME_MCP_URL` | 可选 | 简历 MCP 的 LiteLLM 代理 endpoint；本机默认 `http://localhost:4000/resume_mcp/mcp`，Compose app/worker 使用 `http://litellm:4000/resume_mcp/mcp`。 |
| `RESUME_DATABASE_URL` | 可选 | 业务库 DSN，默认 `postgresql://resume:123456@localhost:5432/resumes`，仅 resume-mcp 读写；Compose 中连接仅内网可达的 `postgres:5432`。生产环境使用 secret 注入。 |
| `DATABASE_URL` | 默认启用，Compose 自动覆盖 | 平台库 DSN，默认 `postgresql://resume:123456@localhost:5432/compony_agents`（与业务库 `resumes` 同实例、分库），存放 checkpoint、长期 Store 与 `agent_tasks` 队列；API 启动即使用，要求数据库可达。显式置空才回退进程内后端（重启不保留 state，且不能运行持久任务 Worker）。Compose 自动连接私有 PostgreSQL。 |
| `ENABLED_MODULES` | 可选 | 以逗号分隔的启用模块 ID，默认 `*`；模块 manifest 位于 `src/compony_agents/config/modules/`。 |
| `RESUME_HOST_FILE_DIR` | Compose 简历解析 | 宿主机简历 PDF 目录，默认 `./data/resumes`；app/worker 只读挂载，并只接受该目录内的文件。 |
| `ASYNC_TASK_POLL_SECONDS` / `ASYNC_TASK_LEASE_SECONDS` / `ASYNC_TASK_MAX_ATTEMPTS` | 可选 | 后台 workflow Worker 轮询间隔、lease 和最大尝试次数。 |
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | Compose PostgreSQL 初始化 | 业务库名 / 用户 / 密码，默认 `resumes` / `resume` / `123456`；平台库 `compony_agents` 由 `docker/postgres/init-databases.sql` 在容器首次初始化时创建。示例默认值只用于本地开发，部署环境必须覆盖密码。 |
| `LOG_LEVEL` | 当前无需设置 | 示例配置中的预留项；当前应用尚未据此设置日志级别。 |
>>>>>>> 056a68643c0e639af2b25e44de24167af15b529f

`.env.example` 是全部环境变量和默认值的来源。通常只需关注以下几组：

| 配置 | 用途 |
| --- | --- |
| `OPENAI_MODEL`、`OPENAI_BASE_URL`、`LITELLM_MASTER_KEY` | 模型路由名、LiteLLM endpoint 和应用访问 LiteLLM 的 key；本机 Python 默认连接 `localhost:4000`。 |
| `OLLAMA_API_BASE`、`VLLM_API_BASE`、`*_API_KEY` | LiteLLM 的模型 provider 地址和可选云端凭据；容器访问宿主机服务默认使用 `host.docker.internal`。 |
| `ENABLED_MODULES`、`AGUI_AGENT_DOMAIN` | 启用的业务模块和主 Agent 优先提示的领域；默认启用模块 manifest 中标记为 enabled 的模块，并以 resume 为优先领域。 |
| `AGUI_API_KEY`、`AGUI_ALLOWED_ORIGINS` | 可选 API Bearer token 和浏览器 CORS origin。 |
| `AGENT_CONFIG_DIR`、`MODULE_CONFIG_DIR`、`MCP_CONFIG_PATH` | 本机 Python 运行时的可选配置目录覆盖；Compose 使用镜像内默认配置，覆盖时还需为服务配置挂载。 |
| `DATABASE_URL`、`RESUME_DATABASE_URL`、`POSTGRES_USER`、`POSTGRES_PASSWORD` | 分别连接 `agent_platform`（Agent checkpoint/store/后台队列）和 `resumes`（简历 MCP 业务数据）；用户名默认 `admin`，本地开发密码默认 `123456`。本机默认使用 `localhost:5432`；Compose 使用内部 `postgres` 服务地址。 |
| `RESUME_MCP_URL`、`RESUME_FILE_DIR`、`RESUME_HOST_FILE_DIR` | MCP endpoint、本机简历允许读取的目录和 Compose 宿主机 PDF 目录；Compose 使用内部 MCP endpoint 和只读文件挂载。 |
| `AGENT_MEMORY_DIR`、`ASYNC_TASK_*` | 本机 memory 资源目录，以及后台 Worker 的轮询间隔、租约和最大尝试次数。 |
| `APP_PORT`、`LITELLM_PORT` | Compose 映射到宿主机的 API/LiteLLM 端口，默认 `8000`/`4000`。 |

本机 API 连接 LiteLLM 的默认地址是 `OPENAI_BASE_URL=http://localhost:4000/v1`；Compose 中 app/worker 使用服务名访问 LiteLLM，配置由 `compose.yaml` 覆盖为容器网络地址。默认 LiteLLM model alias 是 `qwen-27b`，需确保 Ollama/vLLM 服务及 `config/litellm/config.yaml` 中的路由匹配。云端模型还需设置对应 provider key。

## 本机运行 API

本机源码运行需要 PostgreSQL 和 LiteLLM。示例配置使用 `localhost:5432`；Compose 内的 PostgreSQL 不向宿主机发布端口，因此用一个 loopback-only 容器提供本机数据库：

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

<<<<<<< HEAD
`pg_isready` 对两个数据库都返回 accepting connections 后再启动 API。初始化脚本和 `POSTGRES_USER=admin` 只对新建数据 volume 生效；旧 volume 保留首次初始化时的账号和密码。若要复用旧 volume，先将 `.env` 中 `POSTGRES_USER` 及两个 DSN 的用户名/密码改为该 volume 实际使用的凭据。以前的默认账号是 `resume`。旧 volume 尚无 `agent_platform` 时，可用原账号创建：

```bash
docker exec compony-agents-dev-postgres \
  psql -U resume -d resumes -c 'CREATE DATABASE agent_platform OWNER resume;'
```

若使用旧版 Compose volume，将命令中的 `docker exec compony-agents-dev-postgres` 替换为 `docker compose exec postgres`。只在确认 `agent_platform` 尚不存在时创建；自定义过用户名的数据库需替换为实际账号。若要保留旧版写入 `resumes` 的 checkpoint、Store 或任务数据，还需另行迁移这些平台表；简历记录仍留在 `resumes`。示例容器使用 loopback 端口和本地开发密码；不要将此密码用于共享或部署环境。容器停止/启动可使用 `docker stop compony-agents-dev-postgres` / `docker start compony-agents-dev-postgres`。

服务地址为 `http://localhost:8000`；另开终端检查服务和模块发现：
=======
本机 API 快速开始不需要简历 MCP，但需要 PostgreSQL：`DATABASE_URL` 默认非空并指向 `localhost:5432`，未启动数据库时 `make run` 会在 lifespan 阶段报错（要临时用进程内 checkpoint/store 并跳过 Worker，可将 `DATABASE_URL` 显式置空）。要在本机运行简历解析，还需额外启动简历 MCP。可用下面的 loopback-only PostgreSQL 容器作为本地开发依赖（卷会保留数据）：

```bash
docker run --name compony-agents-dev-postgres -d \
  --restart unless-stopped \
  -p 127.0.0.1:5432:5432 \
  -e POSTGRES_DB=resumes \
  -e POSTGRES_USER=resume \
  -e POSTGRES_PASSWORD=123456 \
  -v compony-agents-dev-postgres-data:/var/lib/postgresql/data \
  -v "$PWD/docker/postgres/init-databases.sql:/docker-entrypoint-initdb.d/10-init-databases.sql:ro" \
  postgres:17-alpine
```

等待数据库就绪（`docker exec compony-agents-dev-postgres pg_isready -U resume -d resumes` 返回 accepting connections）。示例 `.env` 中的 `RESUME_DATABASE_URL`（业务库 `resumes`）与 `DATABASE_URL`（平台库 `compony_agents`）已默认指向该实例的两个分库，本机 API 的持久化 state、memory 和后台任务开箱可用；若更改了密码，需同步更新这两个 DSN。再启动 LiteLLM 代理和简历 MCP 服务：
>>>>>>> 056a68643c0e639af2b25e44de24167af15b529f

```bash
curl -fsS http://localhost:8000/healthz
curl -fsS http://localhost:8000/modules
curl -fsS http://localhost:8000/agents
```

`/healthz` 只确认 API 存活，不会验证模型或数据库。`DATABASE_URL` 默认启用 PostgreSQL checkpoint/store 和持久任务；仅在显式清空该变量时，checkpoint/store 才回退到进程内实现，重启后不保留。完整简历解析和检索还需要 resume MCP，可使用下节的全栈 Compose。

## 全栈简历流程

全栈 Compose 启动 Agent API、Worker、resume MCP、PostgreSQL 和 LiteLLM。首次创建 PostgreSQL volume 时，初始化脚本会创建 `agent_platform`；`POSTGRES_DB`（默认 `resumes`）承载简历业务数据。两个库使用同一 PostgreSQL 实例和凭据。旧版 Compose volume 不会自动执行初始化脚本，启动 app 前按本节前述说明补建 `agent_platform`；原有平台表不会自动迁移。`POSTGRES_PASSWORD` 默认是仅供本地开发的 `123456`；共享或部署环境必须设置强密码。默认简历输入目录是 `./data/resumes`，通过 `RESUME_HOST_FILE_DIR` 可更换。把 PDF 放入该目录后，Agent/Worker 仅以只读方式访问。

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
    "messages": [{"id": "user-1", "role": "user", "content": "你好"}],
    "tools": [],
    "context": []
  }'
```

真实简历处理请求还需模型可用，并在 Agent 指令中传入已挂载目录下的 PDF 路径。服务职责和解析/检索数据流见[架构文档](./docs/architecture.md)。

常用运维命令：

```bash
docker compose logs -f app worker resume-mcp litellm
docker compose down
```

`docker compose down` 保留数据库和 memory volumes。`docker compose down -v` 会删除持久化数据，仅在确定需要清空本地数据时使用。Compose 的 PostgreSQL 不向宿主机发布端口。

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
make run-worker
```

`resume-mcp` 需要 `RESUME_DATABASE_URL`；Worker 需要 PostgreSQL `DATABASE_URL`，并依赖 LiteLLM/MCP endpoint。两个进程都不是本机 API 快速启动的必需项。
