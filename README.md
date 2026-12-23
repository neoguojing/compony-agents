# compony-agents

面向企业多领域 Agent 的 Python 项目模板，使用 LangGraph / DeepAgents 作为 Agent 运行时基础，并预留 MCP、工具、技能和本地 Agent 配置扩展点。

## 快速开始

需要 Python 3.11+ 和 [uv](https://docs.astral.sh/uv/)。`make venv` 会在项目根目录创建并同步 `.venv`；`make test`、`make check`、`make run` 等目标会自动确保开发环境和依赖已就绪。

完整的本地开发、环境变量、Docker 启动、外部 OpenBot/AG-UI 接入和 CI 流程见 [develop.md](./develop.md)。

```bash
cp .env.example .env
make install
make test
docker compose up -d --build litellm
make run
```

服务启动后访问 `http://localhost:8000/healthz` 和 `http://localhost:8000/agents`。默认模型别名 `qwen-27b` 经 LiteLLM 连接宿主机 Ollama；在 `.env` 中按需配置 Ollama/vLLM 地址或云端 provider key。

开发环境管理：`make shell` 进入虚拟环境 shell；`make clean-venv && make venv` 重建虚拟环境；需要指定解释器时可执行 `make venv PYTHON=python3.12`。无需手动激活环境，Make 目标通过 `uv run` 使用 `.venv`。

## 项目结构

```text
.
├── .dockerignore                # Docker build context exclusions
├── .github/workflows/           # CI：锁文件、lint、测试和构建
├── agents/
│   ├── domains/<domain>/        # 领域 Agent 配置：agent.md、subagents/、skills/
│   ├── memory/<domain>/         # 领域 memory/AGENTS.md；本地/运行时数据，不进 Git
│   └── mcp/                     # MCP client 的 servers.toml 配置
├── config/litellm/              # LiteLLM 模型路由与 Proxy 配置
├── docker/
│   ├── app/Dockerfile           # FastAPI / Agent 应用镜像
│   ├── mcp/Dockerfile           # 独立 MCP server 镜像
│   ├── litellm/Dockerfile       # 基于官方镜像封装 LiteLLM 配置
│   └── openbot/Dockerfile       # 基于官方 OpenBot 镜像的 Linux 部署包装
├── src/compony_agents/
│   ├── agents/                  # Agent 配置发现、DeepAgents runtime、MCP client、主 Agent 组装
│   ├── domains/<domain>/        # 需要时创建：领域 Python 业务逻辑与工具实现
│   ├── agui.py                  # AG-UI 协议适配与认证
│   ├── api.py                   # FastAPI 接口
│   ├── mcp_server.py            # 对外 MCP tools：list_agents / invoke_agent
│   └── settings.py              # 环境变量与服务配置
├── tests/                       # 与 src/、agents/ 结构对应的自动化测试
├── compose.yaml                 # 本地多服务编排
├── compose.openbot.yaml         # OpenBot Docker UI 覆盖配置
├── LICENSE                      # 项目许可证
├── Makefile                     # 开发、检查、构建和容器命令
└── pyproject.toml               # Python 依赖、打包和工具配置
```

### 结构审查结论

- 根目录 `agents/` 存放可编辑的领域提示词、子 Agent/Skill 文件和 MCP 连接配置；`src/compony_agents/agents/` 是这些文件的 Python 加载器与运行时，两者职责不同，不是重复代码。
- 领域工具的实现属于 Python 源码，应放入 `src/compony_agents/domains/<domain>/`，并由主 Agent 组装层显式注册。该目录在当前模板中尚未创建，只有新增实际领域代码时再创建；不再保留一个不会被运行时读取的空 `agents/domains/<domain>/tools/` 占位目录。
- `docker/app`、`docker/mcp`、`docker/litellm` 分别对应可独立构建的服务，文件内容有少量共同构建步骤，但入口和运行依赖不同；保留独立 Dockerfile 有助于服务级构建和部署。
- `agents/memory/` 是开发时的本地记忆文件位置；Compose 运行时使用持久化 volume 覆盖容器内路径。生产环境应使用有访问控制和保留策略的持久化存储。

### 目录职责与开发规范

| 需求 / 改动 | 放置位置 | 规范 |
| --- | --- | --- |
| 新业务领域的 Agent 指令 | `agents/domains/<domain>/agent.md` | 目录名就是调用时的 `domain`；使用小写 snake_case；只放指令和领域配置 |
| 专业子 Agent | `agents/domains/<domain>/subagents/<name>/agent.md` | 一个职责一个目录；运行时自动发现并注册为 DeepAgents subagent |
| 可复用技能 | `agents/domains/<domain>/skills/<name>/SKILL.md` | 按 Agent Skills 格式提供 YAML frontmatter（`name`、`description`）和步骤；运行时按领域挂载 |
| MCP client 要调用的外部 MCP server | `agents/mcp/servers.toml` | 使用 `langchain-mcp-adapters` 支持的 transport 配置；密钥用环境变量占位符，不提交明文 |
| 本项目作为 MCP server 对外提供能力 | `src/compony_agents/mcp_server.py` | 独立服务进程；通过 MCP 工具暴露 Agent 查询/调用能力，不是主 Agent 本身 |
| MCP server / API / 应用集成 | `src/compony_agents/agents/` 或 `src/compony_agents/mcp_server.py` | 通用 Agent/MCP 运行时放公共目录；对外 MCP tools 在 `mcp_server.py` 注册 |
| 领域业务逻辑、工具实现 | `src/compony_agents/domains/<domain>/` | 需要领域代码时再创建 Python 包；用 LangChain `@tool` 或 `BaseTool` 实现，显式传给 `create_domain_agent(..., tools=...)`；不要把可执行代码放到提示词配置目录 |
| 领域工具的接入点 | API、worker 或业务调用层 | 从 `compony_agents.domains.<domain>` 导入工具，再传 `tools=`；不在 Agent 配置发现时隐式导入业务代码 |
| 领域 memory / Agent 上下文 | `agents/memory/<domain>/AGENTS.md` | 仅存非敏感、适合持久化的上下文；被 git 忽略；生产环境应使用受控的持久化存储 |
| 应用配置 | `src/compony_agents/settings.py` + `.env.example` | 新增配置时同时添加类型化 setting 和脱敏环境变量示例；密钥不写入源码 |
| LiteLLM 配置 | `config/litellm/` | 管理模型别名和路由；上游 key 由环境变量注入 |
| 容器服务 | `docker/<service>/Dockerfile` | 每个服务独立 Dockerfile；Compose 中以仓库根为 build context，便于复用 `src/`、`agents/`、`config/` |
| OpenBot 客户端连接 | OpenBot 自身的设置/部署配置 | 在 OpenBot 配置本项目的 AG-UI URL 和可选 Bearer token；本仓库不维护 OpenBot 镜像或启动配置 |
| 测试 | `tests/` | 与被测模块/领域对应命名；单元测试不依赖外部模型或真实 MCP server |

领域 Agent 通过 `create_domain_agent("customer_support")` 按名称加载 `agents/domains/customer_support/`。需要执行时调用 `invoke_domain_agent()`；自定义工具由调用方显式传入，避免不同业务领域互相导入或意外暴露工具：

```python
from compony_agents.agents.runtime import create_domain_agent
from compony_agents.domains.customer_support.tools import CUSTOMER_SUPPORT_TOOLS

agent = create_domain_agent("customer_support", tools=CUSTOMER_SUPPORT_TOOLS)
```

上例中的 `tools.py` 是添加领域工具时在 `src/compony_agents/domains/customer_support/` 下创建的模块；注册表不会自动导入它。添加新领域时，先建立该领域配置目录，再按需要建立同名 Python 包；MCP tools 则通过 `load_mcp_tools("agents/mcp/servers.toml")` 加载后按相同方式显式传入。

通过主 Agent 调度多个领域时，工具需按领域映射传入，避免跨领域暴露：

```python
from compony_agents.agents.main_agent import create_main_graph
from compony_agents.domains.customer_support.tools import CUSTOMER_SUPPORT_TOOLS

graph = create_main_graph(
    domain_tools={"customer_support": CUSTOMER_SUPPORT_TOOLS},
)
```

## 主 Agent、MCP 与 AG-UI

MCP 与 Agent **职责独立、可组合**：Agent 是做推理和工具选择的运行时；MCP 是工具/资源的通信协议。Agent 不依赖 MCP 也能运行，配置了 MCP client 后可以把 MCP server 暴露的 tools 注入 Agent。此仓库的 `mcp` Compose 服务是一个独立 MCP server，反过来把本项目的 Agent 能力提供给其他 MCP client；它不是主 Agent 运行图。外部 MCP tool 的连接配置在 `agents/mcp/servers.toml`。

主 Agent 的组装入口在 `src/compony_agents/agents/main_agent.py`：它是通用监督 Agent，负责理解目标、规划委派、汇总领域结果；运行时扫描 `agents/domains/*/agent.md`，把每个领域编译为 DeepAgents `CompiledSubAgent` 并注册给主 Agent。领域 Agent 保持独立提示词、子 Agent、技能、记忆和专属工具，不把领域工具暴露给主 Agent 或其他领域。新增/修改领域配置后重启服务即可重新发现。AG-UI 适配层将主 Agent 包装为兼容 OpenBot 等客户端的流式 endpoint。`AGUI_AGENT_DOMAIN` 仅作为相关请求的优先领域提示，不限制其他领域的委派。

```text
OpenBot (AG-UI client)
  └── POST /agent (AG-UI SSE events; GET /agent/capabilities)
        └── src/compony_agents/agui.py
              └── OpenBotAgent / RunGuidanceMiddleware
                    └── main_agent.py -> DeepAgents/LangGraph
                          ├── domain tools
                          └── optional MCP client tools
```

本地 API endpoint 为 `http://localhost:8000/agent`，能力发现地址为 `http://localhost:8000/agent/capabilities`。OpenBot 是独立的 AG-UI 客户端，不属于本项目应用运行时，也不需要由本项目构建或启动容器。OpenBot 在宿主机运行时配置 `http://localhost:8000/agent`；若它由其他 Compose 项目运行且接入同一 Docker network，则使用 `http://app:8000/agent`；跨主机或浏览器访问时配置 Agent API 的实际可达地址，并将浏览器 origin 加到 `AGUI_ALLOWED_ORIGINS`。

配置非空 `AGUI_API_KEY` 后，AG-UI endpoint 和 capabilities route 需要 `Authorization: Bearer <AGUI_API_KEY>`；OpenBot 客户端也必须发送同一密钥。未配置密钥时，协议 endpoint 可用于本地开发，但 OpenBot run-guidance 不会被提升为受信任的系统指令。生产部署应设置密钥并通过企业认证/网络策略限制访问。AG-UI 默认使用进程内 checkpoint，仅适合开发或单副本运行；生产多副本应注入持久化 LangGraph checkpointer。

AG-UI endpoint 使用 `ag-ui-langgraph` 的 LangGraph/FastAPI 适配器，负责输入映射、run/checkpoint 关联和标准 SSE 事件，避免手写协议事件流。主 Agent 暴露给 OpenBot 的交互是 AG-UI；MCP 是 Agent 内部可选的工具接入协议，两者不是替代关系。

### Agent 运行时

依赖中包含 LangGraph、DeepAgents、LangChain OpenAI 适配器和 MCP 适配器。`create_main_graph()` 构造通用监督 Agent，按领域动态发现并委派给隔离的领域子图；`create_domain_agent()` 仍可用于直接创建单个领域 Agent。`invoke_domain_agent()` 会加载本地技能文件和可选的 memory `AGENTS.md`。通过 `create_main_graph(..., domain_tools={...})` 显式按领域注入工具；传给 `tools=` 的工具只供主 Agent 使用。MCP server 定义可通过 `load_mcp_tools()` 加载后按相同规则传入。DeepAgents 的 `AsyncSubAgent` 面向远端 Agent Protocol 服务及后台任务；当前模板采用本地编译子图，以保留领域 Agent 的完整运行时配置。模型可通过 `OPENAI_BASE_URL` 指向 LiteLLM。示例：

```python
from compony_agents.agents.mcp import load_mcp_tools
from compony_agents.agents.runtime import invoke_domain_agent

tools = await load_mcp_tools("agents/mcp/servers.toml")
result = invoke_domain_agent("customer_support", "你好", tools=tools)
```

## 容器部署

```bash
docker compose up --build app mcp litellm
```

LiteLLM Proxy 地址为 `http://localhost:4000`，Agent API 地址为 `http://localhost:8000`，MCP Streamable HTTP endpoint 为 `http://localhost:8001/mcp`。MCP server 提供 `list_agents` 和 `invoke_agent` 两个工具。LiteLLM 默认模型别名为 `qwen-27b`，路由及其他模型别名见 `config/litellm/config.yaml`。

MCP 服务目前未内置身份认证；只能在本机或受信任的内部网络使用。部署到共享/公网环境前，应在 MCP 服务前配置企业认证与访问控制。

项目服务镜像各自有独立 Dockerfile，可单独构建：

```bash
docker compose build app
docker compose build mcp
docker compose build litellm
```

也可使用仓库提供的 Docker Compose override 启动官方 OpenBot UI：`docker compose -f compose.yaml -f compose.openbot.yaml up --build -d`，访问 `http://localhost:3010`。

## OpenBot Docker 部署

Linux 宿主机可通过官方 OpenBot 镜像启动浏览器 UI，不需要在宿主机安装桌面客户端：

```bash
cp .env.example .env
docker compose -f compose.yaml -f compose.openbot.yaml up --build -d
docker compose -f compose.yaml -f compose.openbot.yaml ps
```

打开 `http://localhost:3010`。默认 Agent 地址 `http://app:8000/agent` 已作为 Compose 网络内端点预留；在 OpenBot `/bots` 页面创建或编辑 Bot 时，将 AG-UI endpoint 指向该地址。若启用 `AGUI_API_KEY`，同步填写 Bearer token。

完整启动、许可证、模型和网络配置见 [develop.md](./develop.md) 的 OpenBot Docker 部署章节。

## 常用命令

运行 `make help` 查看安装、格式检查、测试、构建和容器命令。首次安装使用 `make install`；`make check` 运行 Ruff 和 pytest；`make build` 构建 Python wheel 和 sdist；`make docker-build` 构建 app、MCP 和 LiteLLM 镜像。也可分别运行 `make docker-build-app`、`make docker-build-mcp`、`make docker-build-litellm` 或 `make docker-build-openbot`。

## 配置

复制 `.env.example` 到 `.env` 并按需填写。常用变量：

| 变量 | 用途 |
| --- | --- |
| `OPENAI_API_KEY` | 预留变量；当前 LiteLLM 模型列表未引用 |
| `LITELLM_MASTER_KEY` | LiteLLM Proxy 主密钥 |
| `LITELLM_BASE_URL` | Agent 调用模型的 OpenAI 兼容 API 地址 |
| `OPENAI_MODEL` | Agent 默认模型名 |
| `OLLAMA_API_BASE` / `VLLM_API_BASE` | 宿主机 Ollama / vLLM 地址 |
| `OPENROUTER_API_KEY` / `GEMINI_API_KEY` / `GROQ_API_KEY` | 可选云端模型 provider 密钥 |
| `LITELLM_HTTP_PROXY` / `LITELLM_HTTPS_PROXY` | 可选 LiteLLM 容器外网代理地址 |
| `AGUI_AGENT_DOMAIN` | AG-UI endpoint 使用的默认业务领域 |
| `AGUI_API_KEY` | 可选 AG-UI Bearer token；部署环境建议设置 |
| `AGUI_ALLOWED_ORIGINS` | 允许直连 Agent API 的浏览器 origin，多个值用逗号分隔；OpenBot 默认使用 `http://localhost:3010` |
| `MCP_PORT` | 本地 MCP Streamable HTTP 服务端口，默认 `8001` |
| `OPENBOT_PORT` / `OPENBOT_IMAGE` | OpenBot 主机端口和官方镜像，默认分别为 `3010` 和 `ghcr.io/copilotkit/openbot:latest` |
| `OPENBOT_BOT_MODEL` | OpenBot 通过 LiteLLM 使用的模型名，默认 `qwen-27b` |
| `CPK_INTELLIGENCE_API_KEY` / `COPILOTKIT_LICENSE_TOKEN` | 可选 OpenBot Intelligence 或许可证凭据，不应提交到 Git |

不要提交 `.env`、Agent memory 内容、生产 MCP 凭据或模型密钥。
