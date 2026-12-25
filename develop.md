# 本地开发、镜像启动与 CI 指南

本文覆盖本地 Python 开发、Docker Compose 启动，以及兼容客户端通过 AG-UI 接入的方式。所有命令均从仓库根目录运行。

**建议路径：**只改 Agent 或 API 时，按第 3 节本机启动；需要 PostgreSQL、后台 Worker、简历 MCP 或端到端简历解析时，按第 4 节启动 Compose 全栈。目录和组件关系见[架构文档](./docs/architecture.md)。

## 1. 前置条件

- Python 3.11 或更高版本
- [uv](https://docs.astral.sh/uv/)
- Docker Engine 和 Docker Compose v2（使用项目 LiteLLM 或启动全栈 Compose 时；若已有可访问的 LiteLLM endpoint 则可不安装）
- 宿主机 Ollama/vLLM，或所选云端模型 provider 的 API key（仅实际运行对应模型请求时需要）

检查工具：

```bash
python3 --version
uv --version
docker compose version
```

## 2. 环境变量

先创建本地配置文件：

```bash
cp .env.example .env
```

按需编辑 `.env`。`.env` 已加入 Git 忽略规则，不要提交密钥。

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

请求失败时，先确认 `LITELLM_MASTER_KEY` 在 app 和 LiteLLM 两端一致、`OPENAI_MODEL` 存在于 LiteLLM `model_list`，再按 provider 检查模型服务或对应 key。默认 `qwen-27b` 需要宿主机 Ollama 正在运行且已下载该模型；只有云端 provider 才需要相应云端 key。

## 3. 本机 Python 开发

Makefile 使用 uv 在仓库根目录创建和同步 `.venv`，无需手动创建虚拟环境：

```bash
make venv
make check
```

`make test`、`make lint`、`make run` 和 `make run-resume-mcp` 也会自动确保开发依赖已同步。常用环境管理命令：

```bash
make shell                         # 进入使用 .venv 的 shell
make clean-venv && make venv PYTHON=python3.12  # 更换解释器并重建环境
make clean-venv && make venv        # 删除并重建 .venv
```

### 本机运行 API

主机上的应用默认连接 `http://localhost:4000/v1`。先在 Docker 中单独启动 LiteLLM，再在主机运行应用：

```bash
docker compose up -d --build litellm
make run
```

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

```bash
docker compose up -d --build litellm resume-mcp
```

停止/重启本机数据库容器可分别使用 `docker stop compony-agents-dev-postgres` 和 `docker start compony-agents-dev-postgres`。以上 Compose 命令会按依赖启动项目 PostgreSQL 和简历 MCP；本机运行的应用仍需通过 LiteLLM 访问 MCP。Compose 自带的 PostgreSQL 不发布宿主机端口，不能直接供主机上的 Python 服务访问；使用全栈 Compose 时不需要单独启动数据库或 MCP 服务。

LiteLLM 本地地址为 `http://localhost:4000`，Agent API 为 `http://localhost:8000`，简历 MCP 代理 endpoint 为 `http://localhost:4000/resume_mcp/mcp`。MCP 请求会使用 `LITELLM_MASTER_KEY` 作为 `x-litellm-api-key`。默认模型为宿主机 Ollama 中的 `qwen3.8:27b`；容器访问宿主机使用 `host.docker.internal` 地址。关闭本地 LiteLLM：

```bash
docker compose stop litellm
```

## 4. 本地 Docker 镜像全栈启动

本项目的 Compose 构建并启动 Agent API、Worker、简历 MCP、PostgreSQL 和 LiteLLM：

```bash
cp .env.example .env       # 已有 .env 时跳过
# 编辑 .env，为 LITELLM_MASTER_KEY 设置私有值，并确认宿主机 Ollama/vLLM 地址可从容器访问
docker compose config --quiet
docker compose up --build -d
docker compose ps
```

默认启动的服务：

| 服务 | 本机地址 | 用途 |
| --- | --- | --- |
| `app` | `http://localhost:8000` | FastAPI、主 Agent 和 AG-UI endpoint |
| `resume-mcp` | LiteLLM 上游 `http://resume-mcp:8002/mcp` | 私有简历 CRUD MCP；仅 LiteLLM 经内部网络访问，不映射宿主机端口 |
| `worker` | 无宿主机端口 | PostgreSQL 持久化后台任务；启动时等待 app 健康检查通过 |
| `postgres` | 仅内部网络 `postgres:5432` | 简历、Agent checkpoint/store 和任务队列数据库；不发布宿主机端口，数据保存在 `resume-postgres-data` volume |
| `litellm` | `http://localhost:4000` | 模型 Proxy |

所有启用的服务都进入 `healthy` 后，可做基础 smoke test：

```bash
curl -fsS http://localhost:8000/healthz
curl -fsS http://localhost:8000/agents
```

若配置了 `AGUI_API_KEY`，AG-UI 请求需增加 `-H "Authorization: Bearer <AGUI_API_KEY>"`。

查看运行状态和日志：

```bash
docker compose ps
docker compose logs -f app worker resume-mcp litellm
```

停止服务但保留 Agent memory volume：

```bash
docker compose down
```

`docker compose down -v` 会删除 Compose 管理的 memory volume，仅在确定要清除持久化数据时使用。

### 端到端 AG-UI 请求

`/agent` 接收 AG-UI `RunAgentInput` 并通过 SSE 返回标准事件。配置了 `AGUI_API_KEY` 时，请求必须带对应 Bearer token：

```bash
curl -N http://localhost:8000/agent \
  -H 'Accept: text/event-stream' \
  -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer <AGUI_API_KEY>' \
  --data '{
    "threadId": "local-thread-1",
    "runId": "local-run-1",
    "messages": [
      {"id": "user-1", "role": "user", "content": "你好"}
    ],
    "tools": [],
    "context": []
  }'
```

未设置 `AGUI_API_KEY` 时，本地开发可以省略 `Authorization` header。默认 `qwen-27b` 需要 Ollama 正在运行并已下载 `qwen3.8:27b`；若切换至云端别名，则需填写对应 provider 的有效 API key。健康检查只验证服务存活，不会验证模型推理。

## 5. AG-UI 客户端接入

兼容 AG-UI 的客户端应使用：

| 客户端运行位置 | Agent endpoint |
| --- | --- |
| 与 API 同一宿主机 | `http://localhost:8000/agent` |
| 同一 Docker Compose network 的另一个服务 | `http://app:8000/agent` |
| 其他主机、集群或浏览器 | 配置该环境可访问的 Agent API URL，例如 `https://agents.example.com/agent` |

浏览器跨域访问时，将客户端网页 origin 加入 `AGUI_ALLOWED_ORIGINS` 并重启 `app`。若配置了 `AGUI_API_KEY`，客户端对 `/agent` 发送 Bearer token；OPTIONS 预检请求不需要 token。

## 6. 项目开发与持续集成

推荐日常开发循环：

1. 在 `src/compony_agents/config/domains/<domain>/` 添加领域指令、子 Agent 和技能；领域 Python 工具放在 `src/compony_agents/domains/<domain>/`。
2. 新增配置项时同步修改 `src/compony_agents/settings.py` 和 `.env.example`；不要提交密钥或真实 memory。
3. 业务工具通过主 Agent 构造函数显式注入；LiteLLM 上游 MCP server 在 `config/litellm/config.yaml` 配置，客户端 endpoint/header 在 `src/compony_agents/config/mcp/servers.toml` 配置。新增独立 MCP server 时在 `src/compony_agents/mcp_servers/<service>/` 建立服务包，并同步添加服务专属 Dockerfile/Compose 配置；领域业务逻辑放在 `domains/`。简历 CRUD 经 LiteLLM 代理到内部 `resume-mcp` 和 PostgreSQL。MCP 是可选工具协议，不是主 Agent runtime。
4. 在 `tests/` 添加不依赖真实模型/MCP server 的测试。
5. 本地运行 `make check`；若改了依赖，运行 `uv lock` 并提交更新后的 `uv.lock`。
6. 如改了 Docker/Compose，运行 `docker compose config --quiet` 和 `docker compose build app worker resume-mcp litellm`。
7. 提交 Pull Request；GitHub Actions 会执行锁文件同步、Ruff、pytest 和 Python package build。

CI 使用 `uv sync --locked`，如果 `pyproject.toml` 与 `uv.lock` 不一致，流水线会失败。不要在 CI 中使用未锁定的依赖更新来掩盖锁文件缺失。

## 7. 当前本地验证记录

`make check` 执行 Ruff、格式检查和 pytest。Compose 文件可用 `docker compose config --quiet` 检查；部署前还应构建本次涉及的服务镜像并验证其健康检查。

该 smoke test 不会消耗模型 API，也不能证明 Ollama/vLLM 可达或云端 key 有效；真实模型调用需按第 2 节配置模型服务/凭据并按第 4 节发送 AG-UI 请求。
