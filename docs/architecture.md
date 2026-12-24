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
    Supervisor --> Dynamic["Dynamic SubAgent<br/>LangGraph Send fan-out"]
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
        ├── domains/<domain>/             # agent.md、skills、领域子 Agent 指令
        ├── modules/<module>/module.toml  # 模块启停、领域、MCP allowlist、workflow 声明
        └── mcp/servers.toml              # 外部 MCP server transport/endpoint
```

### 配置、业务代码和运行时的区别

- `config/domains/` 是 Agent prompt、skill 等指令资源，不承载可执行业务逻辑。
- `domains/` 是类型化业务逻辑、Schema、LangGraph 和 Repository/MCP adapter。
- `agents/` 是通用 Agent runtime 装配，不是业务实现的存放目录。
- `mcp_servers/<service>/` 是可独立部署的 MCP 进程入口；业务存储仍在相应领域模块。
- `config/modules/<id>/module.toml` 是启用声明，不允许配置动态导入或任意执行代码。

## 3. 文件和类的调用关系

| 入口 | 调用关系 | 作用 |
| --- | --- | --- |
| `api.app` | `api.lifespan` → `get_postgres_resources()` → `PostgresResources.setup()` | 打开进程级共享 pool，初始化 LangGraph saver/store 与任务表；进程退出时通过 `atexit` 关闭。 |
| AG-UI | `register_agui_endpoint()` → `create_agui_agent()` → `create_main_graph()` → `create_deep_agent()` | 将 Supervisor 挂到 `/agent`；Agent graph 在 API 装配时创建，DB 资源在 lifespan 启动时 setup。 |
| 模块发现 | `discover_modules()` → `ModuleManifest` → `WORKFLOW_MODULES` 校验 | 依 `ENABLED_MODULES` 选择 manifest；不支持的 workflow 会在启动装配期显式报错。 |
| 领域 SubAgent | `create_domain_subagents()` → `discover_agents()` / `load_agent()` → `create_domain_agent()` | 将领域指令、skills、本地 `AGENTS.md` 和按领域注入的工具组装成隔离子 Agent。 |
| Memory | `create_memory_tools(module_id)` → `ToolRuntime.store` → PostgreSQL `PostgresStore` | 使用 `("agent-memory", module_id, owner_id)` namespace 隔离业务模块及 user/thread。 |
| MCP 工具 | `load_mcp_server_config()` → `create_mcp_proxy_tool()` → MCP `ClientSession.call_tool()` | 每个模块只暴露 manifest 指定的 MCP server 和 tool names；MCP 错误显式返回。 |
| Resume SubAgent | `create_resume_subagents()` → `create_resume_parser_subagent()` 或 `create_dynamic_subagent()` → `create_resume_parser_graph()` | 单 PDF 和批量文件都复用相同的简历 Schema、业务规则和持久化路径。 |
| 简历保存 | PDF Workflow `save_document` → `MCPResumeRepository.save()` → LiteLLM `/resume_mcp/mcp` → `resume-mcp` `create_resume` → `PostgresResumeStore.create()` | MCP 请求携带 LiteLLM key；MCP 做最终模型验证并写 PostgreSQL。 |
| 后台任务提交 | `submit_background_task` → `PostgresTaskStore.submit()` → `agent_tasks` | owner 从 LangGraph `user_id` 或 `thread_id` 获取；工具立即返回任务 ID。 |
| 后台任务执行 | `AsyncTaskWorker.run_forever()` → `claim()` → 注册的 handler → `complete()` / `fail()` | worker 使用数据库 lease 和 heartbeat；失败重试，耗尽次数后终止。 |
| API 模块查询 | `GET /modules` → `discover_modules()` | 返回当前启用的业务模块和声明能力。 |

## 4. 请求和解析流程

### 4.1 Agent 同步请求

1. 客户端向 `POST /agent` 发送 AG-UI 请求。
2. `agui.py` 将消息交给 `LangGraphAgent`，其 graph 是 `main_agent.py` 中创建的 DeepAgents Supervisor。
3. Supervisor 根据 `ModuleManifest` 可用领域将任务交给一个或多个业务 SubAgent。
4. SubAgent 使用自己的 prompt/skills/memory namespace 和 allowlisted MCP 工具，不与其他业务领域共享工具列表。
5. LangGraph Checkpointer 持久化 graph state；Supervisor 汇总工具/子 Agent 结果并返回 AG-UI 事件。

### 4.2 单份 PDF 简历解析

```mermaid
flowchart TD
    A["提交 PDF path"] --> B["check_file<br/>存在、PDF 标记、可选根目录限制"]
    B --> C["extract_text"]
    C --> D{"文本字符质量达阈值?"}
    D -- 是 --> F["extract_structured"]
    D -- 否 --> E["run_ocr"]
    E --> F
    F --> G["ResumeCreate Schema + 业务校验"]
    G --> H{"合法?"}
    H -- 是 --> I["MCPResumeRepository"]
    I --> J["Resume MCP create_resume"]
    J --> K[("PostgreSQL 简历记录")]
    H -- 否且重试次数未满 --> F
    H -- 两次定向重试后仍失败 --> L["needs_review"]
```

1. `check_file` 检查文件存在、PDF magic header；配置 `RESUME_FILE_DIR` 时，解析后的实际路径必须位于允许根目录内（含 symlink 解析）。
2. `extract_text` 从 PDF 页面抽取文字；去除空白后的字符数低于阈值才调用 OCR。
3. `extract_structured` 使用结构化输出 Schema，并将上一次的校验错误作为定向重试提示。初次抽取后最多重试两次。
4. Schema 验证和简历业务验证都通过才调用 MCP 创建简历；失败返回 `needs_review`，不写数据库。

### 4.3 Dynamic 批量解析

`resume_batch_parser` 将 JSON 数组解析为最多 100 条 PDF path，再由 LangGraph `Send` 为每个项目创建独立的 `process_item` 执行。并发度限制为 4；每项均运行同一 PDF 简历图，结果包含该项成功/失败状态。批量 workflow 的 worker handler 用同一动态图执行后台请求。

### 4.4 Durable 后台任务

1. Supervisor 调用 `submit_background_task(module_id, workflow_id, payload)`，工具只接受 manifest 已启用且注册过 Worker handler 的 workflow。
2. `PostgresTaskStore` 写入 `agent_tasks`，owner 绑定到当前 user 或 conversation thread，接口立即返回 `task_id`。
3. Worker 用 `FOR UPDATE SKIP LOCKED` 原子领取任务，记录 `locked_by`、`locked_at` 和尝试次数；执行期间续租。
4. 成功时写入结果。异常按 `max_attempts` 重新排队；lease 在最终尝试后过期则转为 `failed`，不会无限重跑。
5. 用户/Agent 使用 `get_background_task(task_id)` 查询状态和结果；其他 owner 查询不到该任务。

队列采用 lease 回收，语义是 **at-least-once**：进程可能在业务副作用完成后、任务完成状态写入前退出。可扩展到多个 Worker（例如 `docker compose up --scale worker=2`）；新增 workflow 时应为外部副作用设计幂等键或去重策略。

## 5. PostgreSQL 与文件持久化

- 本机快速开始默认将 `DATABASE_URL` 留空，Agent state 使用进程内后端且重启不保留；配置该变量后启用 PostgreSQL 持久化。Compose 为 app/worker 设置 `DATABASE_URL`，并为简历 MCP 设置 `RESUME_DATABASE_URL`，均连接内部 PostgreSQL。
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
5. 通过 `ENABLED_MODULES=resume,customer_support` 选择部署模块；默认 `*` 启用 manifest 中 `enabled = true` 的模块。显式请求未知或禁用模块会报错。

模块是可插拔的部署组合，不是任意 Python 插件执行沙箱；新增业务代码须随应用包部署并显式注册。跨业务 MCP、schema、worker handler 和数据库迁移也应由模块实现明确管理。
