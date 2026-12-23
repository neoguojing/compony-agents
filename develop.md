# 本地开发、镜像启动与 CI 指南

本文覆盖本地 Python 开发、Docker Compose 启动，以及外部 OpenBot 客户端与 AG-UI 的连接方式。所有命令均从仓库根目录运行。

## 1. 前置条件

- Python 3.11 或更高版本
- [uv](https://docs.astral.sh/uv/)
- Docker Engine 和 Docker Compose v2（执行镜像启动流程时）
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
| `AGUI_AGENT_DOMAIN` | 可选 | 默认 `customer_support`；必须对应 `agents/domains/<domain>/agent.md`，作为主 Agent 的优先领域提示，不限制其他领域委派。 |
| `AGUI_API_KEY` | 本地可选，部署建议配置 | 设置后 `/agent` 和 `/agent/capabilities` 需要 `Authorization: Bearer <key>`。该 key 与 LiteLLM key 用途不同。 |
| `AGUI_ALLOWED_ORIGINS` | 浏览器直连时配置 | 允许访问 Agent API 的网页 origin，多个值以逗号分隔；默认 `http://localhost:3010`。 |
| `APP_PORT` / `LITELLM_PORT` / `MCP_PORT` / `OPENBOT_PORT` | 可选 | 宿主机端口，默认分别为 `8000`、`4000`、`8001`、`3010`。 |
| `PYTHON_BASE_IMAGE` | 可选 | `app` 和 `mcp` 的 Python 基础镜像；默认用 AWS Public ECR 的 Docker Official Python 镜像，避免某些 Linux 主机访问 Docker Hub IPv6 超时。可按环境替换为可达的内部镜像。 |
| `OPENBOT_IMAGE` | 可选 | 官方 OpenBot 镜像，默认 `ghcr.io/copilotkit/openbot:latest`。生产部署建议固定已验证的镜像版本或 digest。 |
| `OPENBOT_BOT_MODEL` | 可选 | OpenBot 框架 Bot 使用的 LiteLLM 模型名，默认 `qwen-27b`。 |
| `CPK_INTELLIGENCE_API_KEY` / `COPILOTKIT_LICENSE_TOKEN` | 可选 | OpenBot Intelligence 或许可证凭据；不要提交到 Git。 |
| `LITELLM_IMAGE` | 可选 | LiteLLM 基础镜像，默认 `ghcr.io/berriai/litellm:main-latest`。 |
| `AGENT_CONFIG_DIR` / `AGENT_MEMORY_DIR` | 通常无需设置 | 源码运行的领域配置和 memory 目录；Compose 会将路径设置为容器路径并挂载 memory volume。 |
| `LOG_LEVEL` | 当前无需设置 | 示例配置中的预留项；当前应用尚未据此设置日志级别。 |

请求失败时，先确认 `LITELLM_MASTER_KEY` 在 app 和 LiteLLM 两端一致、`OPENAI_MODEL` 存在于 LiteLLM `model_list`，再按 provider 检查模型服务或对应 key。默认 `qwen-27b` 需要宿主机 Ollama 正在运行且已下载该模型；只有云端 provider 才需要相应云端 key。

## 3. 本机 Python 开发

Makefile 使用 uv 在仓库根目录创建和同步 `.venv`，无需手动创建虚拟环境：

```bash
make venv
make check
```

`make test`、`make lint`、`make run` 和 `make run-mcp` 也会自动确保开发依赖已同步。常用环境管理命令：

```bash
make shell                         # 进入使用 .venv 的 shell
make clean-venv && make venv PYTHON=python3.12  # 更换解释器并重建环境
make clean-venv && make venv        # 删除并重建 .venv
```

### 本机运行 API 和 MCP

主机上的应用默认连接 `http://localhost:4000/v1`。先在 Docker 中单独启动 LiteLLM，再在主机运行应用：

```bash
docker compose up -d --build litellm
make run
```

如需独立运行 MCP server，在另一个终端执行：

```bash
make run-mcp
```

LiteLLM 本地地址为 `http://localhost:4000`，Agent API 为 `http://localhost:8000`，MCP Streamable HTTP endpoint 为 `http://localhost:8001/mcp`。默认模型为宿主机 Ollama 中的 `qwen3.8:27b`；容器访问宿主机使用 `host.docker.internal` 地址。关闭本地 LiteLLM：

```bash
docker compose stop litellm
```

## 4. 本地 Docker 镜像全栈启动

OpenBot 是独立的 AG-UI 客户端，不是本项目服务，也不是 Agent/MCP/LiteLLM 镜像的构建依赖。本项目的 Compose 只构建和启动 Agent API、MCP 和 LiteLLM：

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
| `mcp` | `http://localhost:8001/mcp` | 对外提供 MCP `list_agents` / `invoke_agent` tools |
| `litellm` | `http://localhost:4000` | 模型 Proxy |

三个服务都进入 `healthy` 后，可做基础 smoke test：

```bash
curl -fsS http://localhost:8000/healthz
curl -fsS http://localhost:8000/agents
curl -fsS http://localhost:8000/agent/capabilities
```

若配置了 `AGUI_API_KEY`，给 capabilities 请求增加 `-H "Authorization: Bearer <AGUI_API_KEY>"`。

MCP 协议握手及工具列表检查：

```bash
curl -sS http://localhost:8001/mcp \
  -H 'Accept: application/json, text/event-stream' \
  -H 'Content-Type: application/json' \
  -H 'MCP-Protocol-Version: 2025-06-18' \
  --data '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
```

查看运行状态和日志：

```bash
docker compose ps
docker compose logs -f app mcp litellm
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

未设置 `AGUI_API_KEY` 时，本地开发可以省略 `Authorization` header。此时 OpenBot 的 run-guidance 不会被信任为系统指令。默认 `qwen-27b` 需要 Ollama 正在运行并已下载 `qwen3.8:27b`；若切换至云端别名，则需填写对应 provider 的有效 API key。健康检查只验证服务存活，不会验证模型推理。

## 5. OpenBot/AG-UI 接入

Linux 宿主机可直接运行官方 OpenBot 镜像。仓库提供 [`docker/openbot/Dockerfile`](./docker/openbot/Dockerfile) 包装和 [`compose.openbot.yaml`](./compose.openbot.yaml) 覆盖配置；基础服务仍由 `compose.yaml` 启动。

```bash
cp .env.example .env
docker compose -f compose.yaml -f compose.openbot.yaml up --build -d
docker compose -f compose.yaml -f compose.openbot.yaml ps
```

打开 `http://localhost:3010`。停止并保留 OpenBot 数据：

```bash
docker compose -f compose.yaml -f compose.openbot.yaml down
```

`OPENBOT_PORT` 可修改主机端口，`OPENBOT_IMAGE` 可固定官方镜像版本，`OPENBOT_BOT_MODEL` 设置通过 LiteLLM 使用的模型名。官方 OpenBot 的 Intelligence/许可证配置取决于所选个人或企业部署方式；本 Compose 以单用户、嵌入式 PostgreSQL 模式启动，并支持通过 `CPK_INTELLIGENCE_API_KEY` 或 `COPILOTKIT_LICENSE_TOKEN` 注入凭据。

在 OpenBot `/bots` 页面将现有 Agent 注册为远程 AG-UI Bot：

| 字段 | Compose 网络内值 |
| --- | --- |
| AG-UI endpoint | `http://app:8000/agent` |
| Authorization header | 配置 `AGUI_API_KEY` 时填写 `Bearer <AGUI_API_KEY>` |
| Allowed private hosts | 默认由 `AGENT_ENDPOINT_ALLOWED_HOSTS=app` 允许 |

OpenBot 未启用时，仍可用 `curl`、其他 AG-UI 客户端或已有前端调用 Agent。

在 OpenBot 的设置界面或发行版对应的配置文件中设置 Agent URL：

| OpenBot 运行位置 | Agent URL |
| --- | --- |
| 与本项目 API 同一宿主机 | `http://localhost:8000/agent` |
| 同一 Docker Compose network 的另一个服务 | `http://app:8000/agent` |
| 其他主机、集群或浏览器 | 配置该环境可访问的 Agent API URL，例如 `https://agents.example.com/agent` |

这是客户端连接配置。跨域浏览器访问时，将 OpenBot UI 的网页 origin 加入 `AGUI_ALLOWED_ORIGINS` 并重启 `app`。若配置了 `AGUI_API_KEY`，OpenBot 客户端必须对 `/agent` 和 `/agent/capabilities` 发送同一个 Bearer token。

## 6. 项目开发与持续集成

推荐日常开发循环：

1. 在 `agents/domains/<domain>/` 添加领域指令、子 Agent 和技能；领域 Python 工具放在 `src/compony_agents/domains/<domain>/`。
2. 新增配置项时同步修改 `src/compony_agents/settings.py` 和 `.env.example`；不要提交密钥或真实 memory。
3. 业务工具通过主 Agent 构造函数显式注入；外部 MCP server 在 `agents/mcp/servers.toml` 配置。MCP 是可选工具协议，不是主 Agent runtime。
4. 在 `tests/` 添加不依赖真实模型/MCP server 的测试。
5. 本地运行 `make check`；若改了依赖，运行 `uv lock` 并提交更新后的 `uv.lock`。
6. 如改了 Docker/Compose，运行 `docker compose config --quiet` 和 `docker compose build app mcp litellm`；涉及 OpenBot 时再运行 `docker compose -f compose.yaml -f compose.openbot.yaml build openbot`。
7. 提交 Pull Request；GitHub Actions 会执行锁文件同步、Ruff、pytest 和 Python package build。

CI 使用 `uv sync --locked`，如果 `pyproject.toml` 与 `uv.lock` 不一致，流水线会失败。不要在 CI 中使用未锁定的依赖更新来掩盖锁文件缺失。

## 7. 当前本地验证记录

本项目镜像已在本地成功构建：`app`、`mcp`、`litellm`、`compony-openbot:local`。合并后的 Compose 配置已通过 `docker compose config --quiet` 校验；App health/agent-list、AG-UI capabilities、CORS preflight 和 MCP `initialize` / `tools/list` 请求已验证。

该 smoke test 不会消耗模型 API，也不能证明 Ollama/vLLM 可达或云端 key 有效；真实模型调用需按第 2 节配置模型服务/凭据并按第 4 节发送 AG-UI 请求。
