# compony-agents

基于 LangGraph 和 DeepAgents 的多领域 Agent 服务。Main Agent 负责理解请求并调度已启用的业务 Domain；当前真实业务 Domain 为 `resume`，支持简历解析、入库和检索。

```text
AG-UI Client → FastAPI → Main Agent / Supervisor → resume Domain
                                               ├─ PDF LangGraph → resume MCP → DB: resumes
                                               └─ MCP search_resumes ────────┘
                      └─ checkpoint / memory / task queue → DB: agent_platform
```

<<<<<<< HEAD
两个逻辑数据库由同一 PostgreSQL 实例承载：Agent 平台数据使用 `agent_platform`，resume MCP 独占简历业务库 `resumes`。

## 快速启动

需要 Docker Compose v2。默认 LiteLLM 模型使用宿主机 Ollama 的 `qwen3.8:27b`；启动前需准备好 Ollama 和该模型。PostgreSQL 默认用户名/密码为 `admin`/`123456`，仅供本地开发，不能用于共享或部署环境。其他模型配置和本机源码运行方式见[开发指南](./develop.md)。

```bash
cp .env.example .env
docker compose up --build -d
```

等待服务健康后验证 API：
=======
需要 Python 3.11+ 和 [uv](https://docs.astral.sh/uv/)；使用随项目提供的 LiteLLM 时还需要 Docker Engine 和 Compose v2。下面是**本机运行 API**的最短路径：应用依赖 LiteLLM 和 PostgreSQL——`.env.example` 中 `DATABASE_URL` 默认指向本机 `localhost:5432`，开箱即启用持久化 checkpoint、长期 memory 和后台任务队列；将该变量置空可退回进程内存储（重启不保留，且无法运行 Worker）。首次启动前，默认模型 `qwen-27b` 需要宿主机 Ollama 正在运行并已下载 `qwen3.8:27b`；也可改用已配置的云端模型。

```bash
cp .env.example .env
make install
docker compose up -d --build litellm
docker run -d --name compony-agents-dev-postgres \
  -p 127.0.0.1:5432:5432 \
  -e POSTGRES_DB=resumes -e POSTGRES_USER=resume \
  -e POSTGRES_PASSWORD=123456 \
  -v "$PWD/docker/postgres/init-databases.sql:/docker-entrypoint-initdb.d/10-init-databases.sql:ro" \
  postgres:17-alpine
make run
```

（快速命令未挂数据卷；持久化数据与完整参数见 [develop.md](./develop.md) 第 3 节。）

另开终端检查 API 和可用领域：
>>>>>>> 056a68643c0e639af2b25e44de24167af15b529f

```bash
curl -fsS http://localhost:8000/healthz
curl -fsS http://localhost:8000/agents
```

`/healthz` 只检查服务状态，不会触发模型调用。全栈服务、端到端简历流程、AG-UI 调用和测试方式见[开发指南](./develop.md)。

<<<<<<< HEAD
## 验证
=======
开发环境管理：`make shell` 进入虚拟环境 shell；`make clean-venv && make venv` 重建虚拟环境；需要指定解释器时可执行 `make venv PYTHON=python3.12`。无需手动激活环境，Make 目标通过 `uv run` 使用 `.venv`。

## 项目结构

```text
.
├── .dockerignore                # Docker build context exclusions
├── .github/workflows/           # CI：锁文件、lint、测试和构建
├── .agent-memory/               # 本地 Agent memory 数据（忽略，不随包发布）
├── config/litellm/              # LiteLLM 模型路由与 Proxy 配置
├── docs/architecture.md         # 系统架构、调用关系和流程
├── docker/
│   ├── app/Dockerfile           # FastAPI / Agent 应用镜像
│   ├── resume-mcp/Dockerfile    # 私有简历 MCP 服务镜像
│   └── litellm/Dockerfile       # 基于官方镜像封装 LiteLLM 配置
├── src/compony_agents/
│   ├── config/                  # 随 Python 包发布的 Agent、MCP 配置和 memory 说明
│   │   ├── domains/             # Agent prompt、subagents、skills
│   │   ├── modules/             # 可部署业务模块 manifest
│   │   ├── memory/README.md     # memory 说明；实际数据不放在安装包
│   │   └── mcp/servers.toml     # MCP client 配置
│   ├── agents/                  # 配置发现、DeepAgents runtime、MCP client、主 Agent 组装
│   ├── domains/                 # 领域 Python 业务逻辑与工具实现
│   ├── platform/                # 模块注册、PostgreSQL 资源和任务队列
│   ├── workers/                 # Durable async workflow worker
│   ├── agui.py                  # AG-UI 协议适配与认证
│   ├── api.py                   # FastAPI 接口
│   ├── mcp_servers/             # 独立 MCP 服务按服务名分包
│   │   └── resumes/server.py    # 内网简历 CRUD 工具
│   └── settings.py              # 环境变量与服务配置
├── tests/                       # 与 src/ 结构对应的自动化测试
├── compose.yaml                 # 本地多服务编排
├── LICENSE                      # 项目许可证
├── Makefile                     # 开发、检查、构建和容器命令
└── pyproject.toml               # Python 依赖、打包和工具配置
```

### 目录职责与开发规范

- `src/compony_agents/config/` 存放随包发布的 Agent 提示词、子 Agent、Skill 和 MCP 配置；`src/compony_agents/agents/` 是加载这些资源的 Python runtime，二者职责不同。所有配置统一收在 Python 包内，不再保留根目录 `agents/`。
- 领域工具和工作流属于可执行 Python 源码，放入 `src/compony_agents/domains/<domain>/`，由应用显式注册。PDF parser 是该目录下的一个实际领域流程；不要把可执行代码放进配置资源目录。
- 本地 memory 数据保存在 `.agent-memory/`（可由 `AGENT_MEMORY_DIR` 覆盖），不随安装包发布也不进 Git；Compose 使用命名 volume。memory 的使用说明随包放在 `src/compony_agents/config/memory/README.md`。
- `docker/app`、`docker/resume-mcp`、`docker/litellm` 分别对应可独立构建的服务，文件内容有少量共同构建步骤，但入口和运行依赖不同；保留独立 Dockerfile 有助于服务级构建和部署。

| 需求 / 改动 | 放置位置 | 规范 |
| --- | --- | --- |
| 新业务领域的 Agent 指令 | `src/compony_agents/config/domains/<domain>/agent.md` | 目录名就是调用时的 `domain`；使用小写 snake_case；只放指令和领域配置 |
| 专业子 Agent | `src/compony_agents/config/domains/<domain>/subagents/<name>/agent.md` | 一个职责一个目录；运行时自动发现并注册为 DeepAgents subagent |
| 可复用技能 | `src/compony_agents/config/domains/<domain>/skills/<name>/SKILL.md` | 按 Agent Skills 格式提供 YAML frontmatter（`name`、`description`）和步骤；运行时按领域挂载 |
| MCP client 要调用的外部 MCP server | `src/compony_agents/config/mcp/servers.toml` | 使用 `langchain-mcp-adapters` 支持的 transport 配置；密钥用环境变量占位符，不提交明文 |
| 新增独立 MCP server | `src/compony_agents/mcp_servers/<service>/server.py` | 每个可独立部署的服务一个 package；服务入口和工具定义归该服务，领域逻辑仍放 `domains/`；Compose 按服务配置网络和运行入口 |
| MCP client / Agent 集成 | `src/compony_agents/agents/` | 通用 Agent/MCP client 运行时放公共目录；不要把不同 MCP server 的工具混在同一入口 |
| 领域业务逻辑、工具实现 | `src/compony_agents/domains/<domain>/` | 需要领域代码时再创建 Python 包；用 LangChain `@tool` 或 `BaseTool` 实现，显式传给 `create_domain_agent(..., tools=...)`；不要把可执行代码放到提示词配置目录 |
| 领域工具的接入点 | API、worker 或业务调用层 | 从 `compony_agents.domains.<domain>` 导入工具，再传 `tools=`；不在 Agent 配置发现时隐式导入业务代码 |
| 领域 memory / Agent 上下文 | `.agent-memory/<domain>/AGENTS.md` | 仅存非敏感、适合持久化的上下文；被 git 忽略；生产环境应使用受控的持久化存储 |
| 应用配置 | `src/compony_agents/settings.py` + `.env.example` | 新增配置时同时添加类型化 setting 和脱敏环境变量示例；密钥不写入源码 |
| LiteLLM 配置 | `config/litellm/` | 管理模型别名和路由；上游 key 由环境变量注入 |
| 容器服务 | `docker/<service>/Dockerfile` | 每个服务独立 Dockerfile；Compose 中以仓库根为 build context，便于复用 `src/` 和 `config/` |
| 测试 | `tests/` | 与被测模块/领域对应命名；单元测试不依赖外部模型或真实 MCP server |

初次贡献可按“配置/Prompt → 领域代码与工具 → 模块 manifest → workflow/worker（仅复杂或后台流程需要）→ 测试”的顺序实施；详细验证命令和 CI 规则见 [develop.md](./develop.md)。

领域 Agent 通过 `create_domain_agent("<domain>")` 按名称加载包内 `config/domains/<domain>/`（当前内置领域为 `resume`，新增领域参照它）。需要执行时调用 `invoke_domain_agent()`；自定义工具由调用方显式传入，避免不同业务领域互相导入或意外暴露工具：

```python
from compony_agents.agents.runtime import create_domain_agent
from compony_agents.domains.warehouse.tools import WAREHOUSE_TOOLS

agent = create_domain_agent("warehouse", tools=WAREHOUSE_TOOLS)
```

上例中的 `tools.py` 是添加新领域工具时在 `src/compony_agents/domains/warehouse/` 下创建的模块；注册表不会自动导入它。添加新领域时，在 `src/compony_agents/config/domains/<domain>/` 添加配置（可复制 `resume/` 的 agent.md、skills、subagents 结构），并按需在 `src/compony_agents/domains/<domain>/` 添加业务代码。MCP tools 可通过 `load_mcp_tools()` 加载包内默认配置，也可显式传入自定义配置文件。

通过主 Agent 调度多个领域时，工具需按领域映射传入，避免跨领域暴露：

```python
from compony_agents.agents.main_agent import create_main_graph
from compony_agents.domains.warehouse.tools import WAREHOUSE_TOOLS

graph = create_main_graph(
    domain_tools={"warehouse": WAREHOUSE_TOOLS},
)
```

### PDF 解析子 Agent

`compony_agents.domains.pdf_parser` 提供专用 LangGraph 流程：检查本地 PDF、提取文本并评估质量、必要时调用 PyMuPDF OCR、按 Pydantic Schema 结构化提取、执行业务校验；校验失败时最多定向重试两次，仍失败则返回 `needs_review`，不会写入数据库。OCR 需要系统安装 Tesseract，并安装所需语言数据（默认 `eng`）。

Schema、业务校验器和 repository 都可由应用注入；默认 `ParsedPDFDocument` 是通用文档 Schema。直接运行图或将其包装为支持异步执行的 DeepAgents `CompiledSubAgent`：

```python
from compony_agents.agents.main_agent import create_main_graph
from compony_agents.domains.pdf_parser import create_pdf_parser_subagent
from compony_agents.settings import get_settings
from langchain_openai import ChatOpenAI

settings = get_settings()
model = ChatOpenAI(
    model=settings.openai_model,
    api_key=settings.litellm_master_key,
    base_url=settings.openai_base_url,
)
pdf_subagent = create_pdf_parser_subagent(model=model, repository=my_document_repository)
graph = create_main_graph(additional_subagents=[pdf_subagent])
```

向该子 Agent 委派时，任务消息必须是 PDF 的本地文件路径。`create_pdf_parser_graph(...).ainvoke({"file_path": path})` 可在不使用监督 Agent 时直接执行。该本地 async subagent 可在主图运行期间异步执行；DeepAgents 的后台 `AsyncSubAgent` 是远端 Agent Protocol 服务接口，与本地编译子图不同。

### 猎头简历数据与 MCP

`compony_agents.domains.resume` 提供简历抽取/持久化 Schema（候选人联系方式、履历、教育、技能与来源文件名）和 PostgreSQL store。独立的 `resume-mcp` 服务暴露 `create_resume`、`get_resume`、`search_resumes`、`update_resume`、`delete_resume` 五个工具；Compose 使用仅加入简历内部网络的 PostgreSQL 17 服务及独立持久化 volume，数据库端口不发布到宿主机。

简历解析专用 graph 使用前述 PDF 文本/OCR/校验流程，要求至少提取邮箱或电话；校验失败经过最多两次重试后转 `needs_review`，通过后由 `MCPResumeRepository` 通过 Streamable HTTP MCP 调用 `create_resume` 入库。解析出的原文件仅保存文件名，不保存主机绝对路径：

```python
from compony_agents.domains.resume import create_resume_parser_subagent

resume_subagent = create_resume_parser_subagent(model=model)
graph = create_main_graph(additional_subagents=[resume_subagent])
```

Compose 中简历 MCP 由 LiteLLM 代理，应用通过 `http://litellm:4000/resume_mcp/mcp` 调用；代理到 MCP 的上游连接使用内部网络，数据库端口不发布到宿主机。Compose 部署由容器内的 `RESUME_DATABASE_URL` 连接数据库。本机运行应用时，简历 MCP endpoint 默认是 LiteLLM 的 `http://localhost:4000/resume_mcp/mcp`；需要简历解析时还需启动 Compose 中的 `resume-mcp` 和 PostgreSQL。请求使用 `x-litellm-api-key: Bearer <LITELLM_MASTER_KEY>`，本机数据库示例见[开发指南](./develop.md)。实际部署仍应配置网络访问控制、认证/TLS 和符合组织要求的隐私、保留及删除策略。

## 主 Agent、MCP 与 AG-UI

MCP 与 Agent **职责独立、可组合**：Agent 是做推理和工具选择的运行时；MCP 是工具/资源的通信协议。Agent 不依赖 MCP 也能运行，配置了 MCP client 后可以把 MCP server 暴露的 tools 注入 Agent。当前部署仅提供内网简历 CRUD MCP；外部 MCP tool 的连接配置在 `src/compony_agents/config/mcp/servers.toml`。

主 Agent 的组装入口在 `src/compony_agents/agents/main_agent.py`：它是通用监督 Agent，负责理解目标、规划委派、汇总领域结果；运行时先按 `config/modules/*/module.toml` 和 `ENABLED_MODULES` 筛选启用模块，再将对应 `config/domains/*/agent.md` 编译为 DeepAgents `CompiledSubAgent` 并注册给主 Agent。领域 Agent 保持独立提示词、子 Agent、技能、记忆和专属工具，不把领域工具暴露给主 Agent 或其他领域。新增/修改模块或领域配置后重启服务即可重新发现。AG-UI 适配层将主 Agent 包装为标准的 Agent 运行与流式 endpoint。`AGUI_AGENT_DOMAIN` 仅作为优先领域提示；若它未启用，则选择第一个已启用领域。

```text
AG-UI Client
  └── POST /agent (AG-UI SSE events)
        └── src/compony_agents/agui.py
              └── LangGraphAgent
                    └── main_agent.py -> DeepAgents/LangGraph
                          ├── domain tools
                          └── optional MCP client tools
```

本地 API endpoint 为 `http://localhost:8000/agent`。任意兼容 AG-UI 的客户端均可通过宿主机地址、同一 Docker network 中的 `http://app:8000/agent` 或部署环境可达的 API 地址接入；浏览器客户端需将网页 origin 加到 `AGUI_ALLOWED_ORIGINS`。

配置非空 `AGUI_API_KEY` 后，AG-UI endpoint 需要 `Authorization: Bearer <AGUI_API_KEY>`。生产部署应设置密钥并通过企业认证/网络策略限制访问。`DATABASE_URL` 默认非空（本机 `localhost:5432`），API 启动即使用 PostgreSQL 持久化 Agent state、memory 和后台任务；仅当显式置空时才回退进程内 checkpoint/store，适合临时开发或单副本。Compose 为 app/worker 自动注入内部 PostgreSQL DSN。

AG-UI endpoint 使用 `ag-ui-langgraph` 的 LangGraph/FastAPI 适配器，负责输入映射、run/checkpoint 关联和标准 SSE 事件，避免手写协议事件流。AG-UI 是面向客户端的 Agent 交互协议；MCP 是 Agent 内部可选的工具接入协议，两者不是替代关系。

### Agent 运行时

依赖中包含 LangGraph、DeepAgents、LangChain OpenAI 适配器和 MCP 适配器。`create_main_graph()` 构造通用监督 Agent，按启用模块发现并委派给隔离的领域子图；`create_domain_agent()` 仍可用于直接创建单个领域 Agent。`invoke_domain_agent()` 会加载本地技能文件和可选的 memory `AGENTS.md`。通过 `create_main_graph(..., domain_tools={...})` 显式按领域注入工具；传给 `tools=` 的工具只供主 Agent 使用。MCP server 定义可通过 `load_mcp_tools()` 加载后按相同规则传入。单次本地 workflow 由编译子图执行；长耗时后台 workflow 通过 PostgreSQL task queue 和 `workers/async_tasks.py` 执行，可提交后查询 task ID。可额外传入 DeepAgents 远端 `AsyncSubAgent`；默认部署不依赖外部 Agent Protocol server。模型可通过 `OPENAI_BASE_URL` 指向 LiteLLM。示例：

```python
from compony_agents.agents.mcp import load_mcp_tools
from compony_agents.agents.runtime import invoke_domain_agent

tools = await load_mcp_tools()
result = invoke_domain_agent("resume", "你好", tools=tools)
```

## 容器部署
>>>>>>> 056a68643c0e639af2b25e44de24167af15b529f

```bash
make check
```

本地 API、Compose 全栈和测试配置见[开发指南](./develop.md)；其余 Makefile 命令可通过 `make help` 查看。

## 代码导航

```text
src/compony_agents/
├── agents/          # Main Agent、Domain runtime、memory/MCP 工具装配
├── config/
│   ├── modules/     # Domain 启用、工具和 workflow 声明
│   ├── domains/     # prompt、skills、prompt-only subagents
│   └── mcp/         # MCP client endpoint 配置
├── domains/         # Domain 业务逻辑、LangGraph 和显式 factory registry
├── mcp_servers/     # 独立 MCP 服务及其存储适配器
├── platform/        # 模块 allowlist、PostgreSQL state 和任务队列
├── workers/         # 后台任务执行循环
├── api.py           # FastAPI endpoints
└── agui.py          # AG-UI 接入
```

## 文档入口

<<<<<<< HEAD
- [开发指南](./develop.md)：环境变量、本地/Compose 启动、AG-UI smoke test、测试和 CI。
- [系统架构](./docs/architecture.md)：运行时、目录边界、简历数据流、MCP 和持久化。
- [新增业务 Domain](./docs/adding-domain.md)：以 resume 为例的目录、代码、配置和注册步骤。
=======
## 常用命令

运行 `make help` 查看安装、格式检查、测试、构建和容器命令。首次安装使用 `make install`；`make check` 运行 Ruff 和 pytest；`make build` 构建 Python wheel 和 sdist；`make docker-build` 构建 app、简历 MCP 和 LiteLLM 镜像。也可分别运行 `make docker-build-app`、`make docker-build-resume-mcp` 或 `make docker-build-litellm`。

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
| `AGUI_AGENT_DOMAIN` | AG-UI endpoint 使用的优先领域提示，默认 `resume`；未启用时回退第一个已启用领域 |
| `AGUI_API_KEY` | 可选 AG-UI Bearer token；部署环境建议设置 |
| `AGUI_ALLOWED_ORIGINS` | 允许直连 Agent API 的浏览器 origin，多个值用逗号分隔；默认 `http://localhost:3000` |
| `AGENT_CONFIG_DIR` | 可选领域配置覆盖目录；默认使用包内 `config/domains/` |
| `AGENT_MEMORY_DIR` | Agent memory 数据目录；默认 `.agent-memory/` |
| `DATABASE_URL` | 平台 PostgreSQL DSN，默认 `postgresql://resume:123456@localhost:5432/compony_agents`（平台库，与 `resumes` 业务库分离、同实例），开箱启用持久化 checkpoint、long-term Store 和后台任务（启动时需数据库可达，否则报错）。显式置空回退进程内 state；Compose 自动注入内部 PostgreSQL DSN |
| `ENABLED_MODULES` | 逗号分隔的业务模块 ID，默认 `*` |
| `RESUME_HOST_FILE_DIR` | Compose 简历 PDF 输入目录，默认 `./data/resumes`；容器只读挂载到 app 和 worker |
| `ASYNC_TASK_POLL_SECONDS` / `ASYNC_TASK_LEASE_SECONDS` / `ASYNC_TASK_MAX_ATTEMPTS` | 后台任务 Worker 轮询间隔、lease 和最大尝试次数 |
| `MCP_CONFIG_PATH` | 可选 MCP 配置覆盖文件；默认使用包内 `config/mcp/servers.toml` |
| `RESUME_MCP_URL` | 简历解析调用的 LiteLLM MCP endpoint；本机默认 `http://localhost:4000/resume_mcp/mcp`，Compose 使用 `http://litellm:4000/resume_mcp/mcp` |
| `RESUME_DATABASE_URL` | 简历 PostgreSQL 连接串；本机默认连接 `localhost:5432`，Compose 内部连接 `postgres:5432`。生产环境通过 secret 注入 |
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | Compose PostgreSQL 初始化参数（业务库名 / 用户 / 密码，默认 `resumes` / `resume` / `123456`）；平台库 `compony_agents` 由 `docker/postgres/init-databases.sql` 自动创建；默认值仅供本地开发，部署必须设置强密码并妥善保管 |
| `POSTGRES_IMAGE` | 可选 PostgreSQL 镜像，默认 `postgres:17-alpine`；部署建议固定已验证的版本或 digest |

不要提交 `.env`、Agent memory 内容、生产 MCP 凭据或模型密钥。
>>>>>>> 056a68643c0e639af2b25e44de24167af15b529f
