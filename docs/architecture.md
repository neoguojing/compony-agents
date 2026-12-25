# Compony Agents 系统架构

## 1. 设计目标与边界

平台以 Supervisor 协调不同业务领域，通过 DeepAgents/LangGraph 组合本地 SubAgent、动态并行子图和 PostgreSQL 持久化后台任务。业务执行能力通过领域代码或独立 MCP 服务提供；模块 manifest 决定某个部署启用哪些业务能力。

模块 manifest 是声明式注册，不会从配置中导入任意 Python 代码。当前可执行 workflow 由 Python 注册表显式允许，避免仅凭配置就开放没有 Worker 实现的队列任务。新增业务按需提供领域 Agent、业务代码和 MCP 能力；只有复杂流程才需要 LangGraph workflow，只有需要后台执行的流程才需要注册 Worker handler。

```mermaid
flowchart TB
    Client["Web UI / AG-UI Client"] --> API["FastAPI + AG-UI"]
    API --> Supervisor["Main Agent / Supervisor"]
    Supervisor --> Domain["业务 SubAgent<br/>领域 prompt / skills / memory / MCP allowlist"]
    Supervisor --> LocalFlow["同步 LangGraph Workflow"]
    Supervisor --> TaskTools["submit / get task tools"]
    TaskTools --> Queue[("PostgreSQL agent_tasks")]
    Queue --> Worker["Async Workflow Worker"]
    Worker --> ResumeFlow["Resume PDF Workflow"]
    LocalFlow --> ResumeFlow
    ResumeFlow --> Model["LLM / LiteLLM"]
    Domain --> Model
    Model --> ResumeMCP["Resume MCP Server"]
    ResumeMCP --> ResumeDB[("PostgreSQL resume records")]
    Supervisor --> Checkpoint[("PostgreSQL Checkpointer + Store")]
    Domain --> Checkpoint
    Supervisor --> Model
    Worker --> Model
    ResumeFlow --> ObjectFiles["共享简历文件目录<br/>app/worker 只读挂载"]
```

### 运行形态

- **Supervisor**：理解目标、决定领域、分派 SubAgent、合并结果，并监督后台任务状态。
- **领域 SubAgent**：从领域配置构建，隔离自己的 prompt、skills、memory namespace 和 MCP 工具 allowlist。
- **同步 SubAgent / Workflow**：在当前 Agent 调用内异步执行；例如单份简历 PDF 解析。
- **Dynamic SubAgent**：使用 LangGraph `Send` 把独立项目并行分派到同一图的节点，限制总批次 100 项、并发 4 项，单项失败作为结果返回，不阻断其他项目。
- **后台任务**：Supervisor 工具将长耗时任务写入 PostgreSQL 队列并立即返回 task ID；独立 Worker 领取并执行。任务使用 owner-scoped 查询、lease/heartbeat 和最大尝试次数。
- **MCP**：简历 MCP 提供实际 CRUD 和存储能力；Agent 不直接操作简历表。
- **PostgreSQL**：LangGraph checkpoint、long-term Store、后台任务和简历业务数据使用 PostgreSQL。Compose 不向宿主机发布数据库端口。

## 2. 目录职责

```text
.
├── docs/architecture.md
├── compose.yaml                         # app / worker / 简历 MCP / PostgreSQL / LiteLLM 网络拓扑
├── docker/
│   ├── app/Dockerfile                   # API 和 Worker 共用的应用镜像
│   └── resume-mcp/Dockerfile            # 简历 CRUD MCP 镜像
└── src/compony_agents/
    ├── api.py                           # FastAPI 生命周期、健康检查、Agent/Module 查询
    ├── agui.py                          # 创建 Supervisor 并注册 AG-UI endpoint
    ├── settings.py                      # 环境变量配置
    ├── agents/
    │   ├── main_agent.py                # Supervisor、领域工具、SubAgent、任务工具组装
    │   ├── runtime.py                   # 领域 Agent/subagent 的发现和构建
    │   ├── registry.py                  # prompt、skill、subagent 配置发现
    │   ├── dynamic.py                   # 基于 Send 的 bounded fan-out 图
    │   ├── memory.py                    # module/user/thread 隔离的 Store 工具
    │   └── mcp.py                       # MCP client、配置读取、受 allowlist 限制的调用工具
    ├── platform/
    │   ├── registry.py                  # ModuleManifest、部署选择、workflow allowlist
    │   ├── persistence.py               # PostgreSQL pool、LangGraph Checkpointer/Store 生命周期
    │   └── tasks/
    │       ├── store.py                 # PostgreSQL durable task 表、claim/lease/retry/result
    │       └── tools.py                 # Supervisor submit/get task 工具
    ├── workers/
    │   └── async_tasks.py               # Worker loop、workflow handler、进程入口
    ├── domains/
    │   ├── pdf_parser/workflow.py       # PDF 校验、文本/OCR、结构化、验证、重试、保存/人工审核
    │   └── resume/
    │       ├── agent.py                 # 简历单件和批量 SubAgent
    │       ├── parser.py                # 简历 Schema、业务校验与 PDF 图装配
    │       ├── models.py                # 简历数据模型
    │       ├── validation.py            # 简历业务规则
    │       ├── mcp_repository.py        # PDF Workflow 到 Resume MCP 的 Repository adapter
    │       └── store.py                 # Resume MCP 使用的 PostgreSQL 读写
    ├── mcp_servers/
    │   └── resumes/server.py            # 简历 CRUD MCP 工具入口
    └── config/
        ├── domains/<domain>/            # agent.md、skills、领域子 Agent 指令
        ├── modules/<module>/module.toml # 模块启停、领域、MCP allowlist、workflow 声明
        └── mcp/servers.toml             # 外部 MCP server transport/endpoint
```

### 配置、业务代码和运行时的区别

- `config/domains/` 是 Agent prompt、skill 等指令资源，不承载可执行业务逻辑。
- `domains/` 是类型化业务逻辑、Schema、LangGraph 和 Repository/MCP adapter。
- `agents/` 是通用 Agent runtime 装配，不是业务实现的存放目录。
- `mcp_servers/<service>/` 是可独立部署的 MCP 进程入口；业务存储仍在相应领域模块。
- `config/modules/<id>/module.toml` 是启用声明，不允许配置动态导入或任意执行代码。

## 3. 启动流程（代码路径与入口）

平台由三个 Python 进程构成，互相独立启动；以下代码路径均相对 `src/compony_agents/`。

### 3.1 API 进程（`make run` → `uvicorn compony_agents.api:app`）

分两个阶段：**导入期装配**（不发生数据库连接和模型请求）与 **lifespan 启动接库**。

阶段 A——导入装配：

| 步骤 | 代码文件 | 关键函数 / 类 |
| --- | --- | --- |
| 创建应用 | `api.py` | `FastAPI(lifespan=lifespan)`、`CORSMiddleware`（`settings.agui_allowed_origins`） |
| 注册 AG-UI endpoint | `agui.py` | `register_agui_endpoint()` → `agents/main_agent.py:create_agui_agent()` |
| 模块发现与校验 | `platform/registry.py` | `discover_modules()` 解析 `config/modules/<id>/module.toml` 为 `ModuleManifest`；`_validate_module_workflows()` 对照 `WORKFLOW_MODULES`，未注册 workflow 在装配期报错 |
| 选择主领域 | `agents/main_agent.py` | `create_main_graph()`：`settings.agui_agent_domain`（默认 `resume`）不在启用领域时回退第一个启用领域 |
| 领域配置加载 | `agents/registry.py` | `load_agent()` / `discover_agents()` 读取 `config/domains/<domain>/agent.md`、`subagents/`、`skills/` |
| 模型客户端 | `agents/main_agent.py` | `ChatOpenAI(...)` 指向 LiteLLM（`settings.openai_base_url` + `litellm_master_key`） |
| PostgreSQL 资源（懒连接） | `platform/persistence.py` | `get_postgres_resources()` → `PostgresResources.__init__()`：`ConnectionPool(open=False)` + `PostgresSaver` + `PostgresStore`；`atexit` 注册关闭 |
| 领域 SubAgent 组装 | `agents/runtime.py`、`agents/memory.py`、`agents/mcp.py` | `create_domain_subagents()` → `create_domain_agent()`；manifest 驱动的 `create_memory_tools(module_id)`、`create_mcp_proxy_tool(server, config, allowed_tools)` |
| Resume SubAgent | `domains/resume/agent.py` | `create_resume_subagents()` → `resume_parser` + `resume_batch_parser`（见 §4） |
| 后台任务工具 | `platform/tasks/tools.py` | 仅当 `DATABASE_URL` 非空：`create_task_tools()` → `submit_background_task` / `get_background_task` |
| Supervisor 编译 | `agents/main_agent.py` | `create_deep_agent(...)`（DeepAgents）→ 回传 `agui.py` 包装为 `LangGraphAgent(name="main_agent")`，并由 `add_langgraph_fastapi_endpoint()` 挂到 `/agent` |

阶段 B——lifespan 启动：

| 步骤 | 代码文件 | 关键函数 / 类 |
| --- | --- | --- |
| 接库并建表 | `api.py` → `platform/persistence.py` | `lifespan()` → `PostgresResources.setup()`：`pool.open(wait=True)`、`PostgresSaver.setup()`、`PostgresStore.setup()`、`PostgresTaskStore.setup()`（建 `agent_tasks`） |
| 失败显式报错 | `api.py` | 数据库不可达时抛 `RuntimeError` 并给出指引；`database_url` 为空则跳过（进程内 `InMemorySaver`/`InMemoryStore`） |
| 运维端点就绪 | `api.py` | `healthz()`、`list_agents()`、`list_modules()` |

### 3.2 Worker 进程（`make run-worker` → `python -m compony_agents.workers.async_tasks`）

| 步骤 | 代码文件 | 关键函数 / 类 |
| --- | --- | --- |
| 强制要求数据库 | `workers/async_tasks.py` | `main()`：`settings.database_url` 为空立即 `RuntimeError` |
| 资源初始化 | `platform/persistence.py` | `get_postgres_resources()` → `PostgresResources.setup()` |
| 任务存储 | `platform/tasks/store.py` | `PostgresTaskStore(pool)` |
| handler 装配 | `workers/async_tasks.py` | `_create_workflow_handlers()` → `domains/resume/parser.py:create_resume_parser_graph()`（`resume.pdf_parse` 直连图）与 `domains/resume/agent.py:create_resume_subagents()` 取 `resume_batch_parser` runnable（`resume.batch_parse`）；handler 键与 `platform/registry.py:WORKFLOW_MODULES` 不一致即 `RuntimeError` |
| 执行循环 | `workers/async_tasks.py` | `AsyncTaskWorker.run_forever()` → `run_once()` → `PostgresTaskStore.claim()`；`_execute()` 期间按 lease 周期 `heartbeat()`，结束 `complete()` / `fail()` |

### 3.3 Resume MCP 进程（Compose `resume-mcp` 服务）

| 步骤 | 代码文件 | 关键函数 / 类 |
| --- | --- | --- |
| MCP server 定义 | `mcp_servers/resumes/server.py` | `FastMCP(...)`；`@mcp.tool()` 注册 `create_resume`、`get_resume`、`search_resumes`、`update_resume`、`delete_resume` |
| 业务存储 | `domains/resume/store.py` | `server.py:_store()` 惰性构造 `PostgresResumeStore(RESUME_DATABASE_URL)`；`_ensure_schema()` 建 `resumes` 表 |
| 进程入口 | `mcp_servers/resumes/server.py` | `__main__`：`mcp.run(transport="streamable-http")` |

### 3.4 LiteLLM（非 Python 代码）

Compose `litellm` 服务按 `config/litellm/config.yaml` 暴露模型别名（如 `qwen-27b` → 宿主机 Ollama）和 `/resume_mcp/mcp` MCP 代理上游。app、worker 及 `MCPResumeRepository` 一律经该代理访问模型与简历 MCP，不直连 `resume-mcp`。

## 4. 运行流程（标注文件与函数的调用链）

### 4.1 AG-UI 同步请求

```mermaid
sequenceDiagram
    participant C as Client
    participant A as api.py / agui.py
    participant S as main_agent.py（Supervisor）
    participant D as runtime.py / domains/*
    participant L as LiteLLM
    C->>A: POST /agent（RunAgentInput）
    A->>A: authorize_agui_requests（Bearer 校验）
    A->>S: LangGraphAgent → create_deep_agent 编译图执行
    S->>L: Supervisor 推理（ChatOpenAI）
    S->>D: 委派领域 SubAgent 或调用任务工具
    D->>L: 结构化抽取 / MCP 工具调用
    D-->>S: 子图结果
    S-->>A: LangGraph 事件（state 经 PostgresSaver 持久化）
    A-->>C: SSE 标准事件流
```

调用链：`agui.py:register_agui_endpoint()` 内的 `authorize_agui_requests` 中间件先做 Bearer 校验 → `ag_ui_langgraph.add_langgraph_fastapi_endpoint()` 把请求映射为 graph 输入 → `agents/main_agent.py:create_main_graph()` 编译的 Supervisor 执行 → 事件流回灌 SSE。会话状态由 `platform/persistence.py:PostgresSaver` 按 `thread_id` 持久化。

### 4.2 单份 PDF 解析（`resume_parser` 子代理与 worker handler 复用同一张图）

```mermaid
flowchart TD
    ENTRY["入口:workflow.py:create_pdf_parser_subagent().run()<br/>或 async_tasks.py:parse_resume_pdf()"] --> CF["check_file"]
    CF --> ET["extract_text<br/>_extract_pdf_text (pypdf)"]
    ET -- "assess_text: 文本充足" --> ES["extract_structured<br/>structured_model.ainvoke"]
    ET -- "assess_text: 文本不足" --> OCR["run_ocr<br/>_ocr_pdf (pymupdf)"]
    OCR --> ES
    ES --> VR["validate_result<br/>ResumeCreate.model_validate<br/>+ validate_resume_business_rules"]
    VR -- "route_validation: 通过" --> SD["save_document<br/>MCPResumeRepository.save()"]
    VR -- "未通过且 attempts ≤ 2" --> ES
    VR -- "未通过且 attempts > 2" --> RR["request_review"]
    SD --> MCP["resume-mcp: create_resume<br/>→ PostgresResumeStore.create()"]
```

图在 `domains/pdf_parser/workflow.py:create_pdf_parser_graph()` 内装配，各节点对应的函数与下游：

| 图节点 | 节点函数（workflow.py 闭包） | 下游调用 / 行为 |
| --- | --- | --- |
| `check_file` | `check_file` | `%PDF-` 魔数校验；`allowed_file_root`（`RESUME_FILE_DIR`）越界检查 |
| `extract_text` | `extract_text` | `asyncio.to_thread(_extract_pdf_text)` → pypdf `PdfReader.extract_text`；加密 PDF 抛 `ValueError` |
| `assess_text` | `assess_text`（条件边） | 去空白字符数 < `min_text_characters` → 路由 `run_ocr` |
| `run_ocr` | `run_ocr` | `_ocr_pdf` → PyMuPDF `page.get_textpage_ocr(language, dpi=200)` |
| `extract_structured` | `extract_structured` | `model.with_structured_output(schema.model_json_schema())` 的 `ainvoke`；携带上一轮 `validation_errors` 作定向重试提示 |
| `validate_result` | `validate_result` | `schema.model_validate`（`domains/resume/models.py:ResumeCreate`）→ 内置规则 → `business_validators`（`domains/resume/validation.py:validate_resume_business_rules`，支持同步/异步） |
| `route_validation` | `route_validation`（条件边） | `save_document` / `extract_structured`（重试）/ `request_review` |
| `save_document` | `save_document` | `domains/resume/mcp_repository.py:MCPResumeRepository.save()` → LiteLLM `/resume_mcp/mcp` → `mcp_servers/resumes/server.py:create_resume` → `domains/resume/store.py:PostgresResumeStore.create()` |
| `request_review` | `request_review` | `status=needs_review`，不落库 |

两个入口的差异只在包装层：子代理入口 `create_pdf_parser_subagent()` 由 `_message_text()` 从最后一条消息取路径、拒绝同步调用（`reject_sync_invocation`），结果序列化为 JSON 消息；worker 入口 `async_tasks.py:parse_resume_pdf` 直接 `graph.ainvoke({"file_path": ...}, thread_id=task_id)`。简历 Schema、校验器与 MCP 仓库由 `domains/resume/parser.py:create_resume_parser_graph()` 注入。

### 4.3 批量解析（Dynamic fan-out）

`agents/dynamic.py:create_dynamic_subagent()` 承载批量：`run()` 把 JSON 数组消息解析为项目列表 → `dispatch` 节点按 `max_items=100` 截断、逐项发 `Send("process_item", ...)` → `process_item` 以 `max_concurrency=4` 调用 `processor`。processor 是 `domains/resume/agent.py:create_resume_subagents()` 里的 `parse_one`（每项独立 `thread_id`），执行与 §4.2 相同的图；单项失败作为该项结果返回，不阻断其他项。后台入口为 `async_tasks.py:parse_resume_batch`。

### 4.4 Durable 后台任务

1. Supervisor 调用 `platform/tasks/tools.py:submit_background_task(module_id, workflow_id, payload)`；workflow 必须在 `ModuleManifest.workflows` 中声明且注册过 handler，owner 由 `_owner_id()` 取 `configurable.user_id`/`thread_id`。
2. `platform/tasks/store.py:PostgresTaskStore.submit()` 写入 `agent_tasks` 表，接口立即返回 `task_id`。
3. Worker `claim()` 用 `FOR UPDATE SKIP LOCKED` 原子领取，记录 `locked_by`、`locked_at` 和尝试次数；`async_tasks.py:AsyncTaskWorker._execute()` 执行 handler 期间循环 `heartbeat()` 续租。
4. 成功 `complete(result)`；异常 `fail(error)`，未达 `max_attempts` 重新排队；lease 在最终尝试后过期则保持 `failed`，不会无限重跑。
5. `platform/tasks/tools.py:get_background_task(task_id)` 按 owner 查询状态和结果；其他 owner 查询不到该任务。

队列采用 lease 回收，语义是 **at-least-once**：进程可能在业务副作用完成后、任务完成状态写入前退出。可扩展到多个 Worker（例如 `docker compose up --scale worker=2`）；新增 workflow 时应为外部副作用设计幂等键或去重策略。

## 5. PostgreSQL 与文件持久化

- **平台库与业务库分库、同实例**：`DATABASE_URL` 指向平台库 `compony_agents`（checkpoint、长期 Store、`agent_tasks` 队列），`RESUME_DATABASE_URL` 指向业务库 `resumes`（简历记录）。本机默认均为 `localhost:5432`、密码 `123456`；平台库由 `docker/postgres/init-databases.sql` 在容器首次初始化时创建。API 启动即启用持久化，要求数据库可达；仅当 `DATABASE_URL` 显式置空时回退进程内后端（重启不保留）。Compose 为 app/worker 与 resume-mcp 分别注入两个内部 DSN，连接同一私有 PostgreSQL 实例。
- **Checkpoint**：`PostgresSaver` 持久化 Agent/workflow 执行状态，可跨请求恢复。
- **长期 Memory**：`PostgresStore` 持久化由业务 Memory tool 保存的 JSON facts；namespace 按 module 和 owner 隔离。此处不是向量检索，不应将其描述为 pgvector 搜索。
- **任务队列**：应用自建 `agent_tasks` 表，保存 payload、状态、租约、尝试次数、错误、结果和所有者。
- **简历业务数据**：简历 MCP 的 `PostgresResumeStore` 读写候选人简历记录；业务访问通过 MCP 工具边界完成。
- **原始 PDF**：Compose 把 `RESUME_HOST_FILE_DIR`（默认 `./data/resumes`）以只读 bind mount 同时挂入 app 和 worker 的 `/var/lib/compony-agents/resumes`。设置 `RESUME_FILE_DIR` 后只允许读取该目录。系统当前未实现 HTTP 上传 API；部署者需先将文件放入共享目录，并确保 app/worker 均能访问。
- **本地配置型 memory**：领域目录下的 `AGENTS.md` 是可选指导文件，与 PostgreSQL Memory tool 的持久化事实分开；Compose 中 `AGENT_MEMORY_DIR` volume 供该类文件和 Agent 资源使用。

## 6. MCP 与部署网络

```mermaid
flowchart LR
    Browser["Client"] -->|AG-UI :8000| App["app"]
    App -->|LLM API| LLM["litellm :4000"]
    App -->|LLM API + MCP| LLM
    Worker["worker"] -->|LLM API + MCP| LLM
    LLM -->|MCP HTTP proxy| ResumeMCP["resume-mcp :8002"]
    App --> PG[("postgres :5432")]
    Worker --> PG
    ResumeMCP --> PG
```

- `app` 和 `worker` 通过 LiteLLM 访问 MCP；LiteLLM 与 `resume-mcp` 使用独立的 `mcp-private` 内部网络。`resume-mcp` 通过专用 `resume-db` 网络访问 PostgreSQL，app/worker 无法绕过 LiteLLM 直连 MCP；数据库没有宿主机端口映射。
- `resume-mcp` 独立承载简历 CRUD 工具；PDF parser 的 `MCPResumeRepository` 只调用 LiteLLM 的 MCP 路由，不直接连接简历数据库或绕过代理访问 MCP。
- 生产部署需要覆盖 Compose 的开发密码、配置认证/网络策略，并按组织隐私与保留策略保护简历和 memory 数据。

## 7. 模块扩展和启停

1. 在 `config/modules/<id>/module.toml` 描述模块 ID、领域、Memory 开关、workflow IDs 和 MCP tool allowlist。
2. 在 `config/domains/<domain>/` 添加 Agent 指令、SubAgent 指令和 skills；需要执行逻辑时在 `domains/<domain>/` 实现代码。
3. 如需 MCP，新增独立 `mcp_servers/<service>/` 入口、配置与 Compose 网络；在 module manifest 中只列出该业务需要的工具。
4. 如需后台 workflow，在 `platform/registry.py` 注册 workflow-to-module/子 Agent 映射，在 `workers/async_tasks.py` 实现 handler，并添加针对性测试。未注册 workflow 会在模块发现时失败，不会被静默放入队列。
5. 通过 `ENABLED_MODULES=resume,<新增模块>` 选择部署模块；默认 `*` 启用 manifest 中 `enabled = true` 的模块。显式请求未知或禁用模块会报错。

模块是可插拔的部署组合，不是任意 Python 插件执行沙箱；新增业务代码须随应用包部署并显式注册。跨业务 MCP、schema、worker handler 和数据库迁移也应由模块实现明确管理。
