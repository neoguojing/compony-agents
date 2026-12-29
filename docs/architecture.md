# 系统架构

本文说明组件边界、运行时装配和主要数据流，不包含启动命令或新增业务的逐步操作。操作见[开发指南](./develop.md)，扩展步骤见[新增业务 Subagent 指南](./add-business.md)。

## Subagent 自注册与发现流程

平台没有中央注册服务；"注册"发生在代码里（构建期），"发现"发生在装配期（进程启动）与运行期（委派）。完整时序：

```mermaid
sequenceDiagram
    participant Dev as 开发者
    participant Reg as subagents/registry.py
    participant Sup as create_main_graph(app 启动)
    participant Biz as Business.create_subagents
    participant Deep as create_deep_agent
    participant LLM as Supervisor(LLM)
    Dev->>Reg: ① 在 BUSINESS_CLASSES 登记 Business 子类(显式,无动态导入)
    Sup->>Reg: ② get_registry() + enabled_businesses() 筛选启用业务
    Sup->>Reg: ③ assemble_supervisor: 校验声明并聚合 subagents
    Reg->>Biz: ④ business.create_subagents() / create_async_subagents()
    Biz-->>Reg: 业务声明/构建的 subagents
    Reg-->>Sup: 校验后的 subagents（异步项已解析协议 URL/headers）
    Sup->>Deep: ⑤ create_deep_agent(subagents=[*sync, *async])
    Deep-->>Deep: ⑥ 按声明模式暴露同步 task 或异步 middleware 五工具
    LLM->>LLM: ⑦ 运行期按 description 委派
```

各步骤的代码落点（resume 实例）：

| 步 | 位置 | 关键行为 |
| --- | --- | --- |
| ① 注册 | `subagents/registry.py` | `BusinessRegistry(BUSINESS_CLASSES)` 工厂实例化业务；唯一手工改动点，未知/禁用 id 装配期即报错 |
| ② 启用过滤 | `BusinessRegistry.enabled_businesses(settings)` | `ENABLED_SUBAGENTS="resume,talent"` 或 `*`；同时作为 `GET /agents` 的发现结果 |
| ③ 校验/聚合 | `BusinessRegistry.assemble_supervisor()` | 工厂筛选启用业务、调用 `business.validate()`、聚合 subagents 并做全局名称查重 |
| ④ 同步装配 | `registry.aggregate_sync_subagents()` → `business.create_subagents()` | 业务提供原生 `SubAgent` / `CompiledSubAgent`（可含 skills、工具与 MCP 客户端包装） |
| ⑤ 异步装配 | `registry.assemble_supervisor()` → `aggregate_async_subagents` → `business.create_async_subagents()` | 业务只声明原生 `AsyncSubAgent`；Registry 装配期解析协议 URL/headers 后交给 deepagents |
| ⑥ 组装 | `main_agent.py:create_main_graph` → `create_deep_agent` | 同一业务不能同时有同步与异步 subagents；名称全局查重 |
| ⑦ 运行期路由 | Supervisor LLM | 同步业务走 `task`；异步业务走 `start_async_task` |

发现语义要点：

- **声明与宿主分离**：`business.py` 中的 `Business` 子类只声明能力与执行模式，不感知协议服务；一个业务只能注册为同步本地 subagent，或异步后台任务，不会重复曝光两种入口。
- **失败前置**：业务 `name` 为空/重复、同步与异步声明混用、`graph_id` 未按 `<biz>.` 命名空间或重复、subagent 重名、未知业务 id——全部在装配期报错；业务契约面缺失由契约测试遍历断言。
- **可观测**：装配结果通过 `GET /agents` 暴露（business/subagents/skills/async_subagents/registered_businesses），部署后可直接核对发现是否符合预期。
- **隔离**：业务工具/技能命名空间按业务 `name` 隔离；Supervisor 看不到业务内部工具，业务之间互不 import。

详细逐步指南：[subagent-registration.md](./subagent-registration.md) · [protocol-server-guide.md](./protocol-server-guide.md) · [mcp-server-guide.md](./mcp-server-guide.md)

## 系统边界

```mermaid
flowchart TB
    Client["AG-UI Client"] --> API["FastAPI / AG-UI"]
    API --> Main["Supervisor (create_deep_agent)"]
    Main -.->|"start/check/cancel_async_task"| Proto["resume-agent-server<br/>(Agent Protocol, 每业务独立进程)"]
    Main --> AsyncResume["resume-async-pdf-parse"]
    Proto --> Graphs["resume.pdf_parse handler"]
    AsyncResume --> Proto
    Graphs --> MCPClient
    MCPClient --> LiteLLM["LiteLLM proxy"]
    LiteLLM --> BizMCP["resume-mcp :8002<br/>(独立业务 MCP 服务)"]
    BizMCP --> ResumeDB[("PostgreSQL: resumes")]
    Main --> State[("PostgreSQL: agent_platform<br/>checkpoint / Store")]
    Proto --> State
    Main --> LiteLLM
    Proto --> LiteLLM
    PDF["Shared PDF directory"] --> Graphs
```

当前唯一注册的真实业务是 `resume`，默认只注册为异步业务；Supervisor 不挂载同步 `resume` Agent（`ResumeSyncBusiness` 仅作同步示例，未登记）。Supervisor 是面向用户的协调者，不包含业务实现；平台支持 deepagents 原生同步 `SubAgent/CompiledSubAgent` 与异步 `AsyncSubAgent`，但每个业务只能选择一种注册方式。

## 分层职责

| 层 | 职责 |
| --- | --- |
| `api.py`, `agui.py` | FastAPI 与 AG-UI 接入；创建 Supervisor graph（AG-UI 运行注入 `AGENT_RECURSION_LIMIT`）。 |
| `main_agent.py` | Supervisor 组装（仅创建模型/资源并消费 `BusinessRegistry` 聚合的 subagents）。 |
| `subagents/` | **业务自包含目录**：`business.py`（`Business` 基类）+ `registry.py` 代码注册表 + 每业务一个目录（业务类 `business.py`、`agent.md`、`skills/`、`mcp/` server、领域代码与 LangGraph）。 |
| `subagents/<biz>/mcp/` | 每业务独立的 MCP 服务（FastMCP + 业务 store），独立进程/独立 compose 服务部署，LiteLLM 按业务配上游。 |
| `protocol_server/` | 自托管 Agent Protocol server：`interface.py`/`server.py` 提供公共接口与端点框架；每个业务在 `servers/` 下拥有独立服务器模块与独立进程入口（`Settings.protocol_server_bind()`，resume 读 `RESUME_PROTOCOL_SERVER_HOST/PORT`），后台 graph 运行；线程/run 持久化到 `agent_platform`。 |
| `persistence.py` | 共享 PostgreSQL 资源：async checkpointer（Lazy 代理）、Store、连接池生命周期。 |

> 已删除的旧机制：`config/modules` manifest 层、`domains/` 顶层包、独立部署的 `mcp_servers/` 服务、自研 `workers/` + `platform/tasks` 持久队列。后台任务能力由 AsyncSubAgent + 每业务独立协议服务器承担；业务注册由代码注册表承担。

## Agent 组装与隔离

1. `subagents/registry.py` 的 `BusinessRegistry` 工厂是唯一业务注册点：实例化 `business_classes`、按 `ENABLED_SUBAGENTS` 过滤启用集合、调用各业务 `create_subagents()` / `create_async_subagents()` 并聚合；未知 id 装配期报错。没有 manifest 动态导入。
2. 同步业务通过 `Business.subagents`（或覆写 `create_subagents()`）提供 deepagents 原生 `SubAgent` / `CompiledSubAgent` 数组；异步业务提供 `AsyncSubAgent` 数组，两者互斥。
3. 业务工具通过 `Business` 参数属性/subagent 数组声明；异步任务由 `protocol_server/servers/` 中按业务独立模块定义、并作为独立进程启动的处理器执行，不会因此额外注册一个同步入口。
4. 同步业务数组由 `Business.create_subagents(model, checkpointer)` 返回，直接聚合进 Supervisor；需要运行时模型/checkpointer 的 `CompiledSubAgent` 在子类覆写该方法构造。
5. 异步业务声明 `Business.async_subagents`（`graph_id` = `<biz>.<workflow>`），`BusinessRegistry.aggregate_async_subagents()` 在装配 Supervisor 时注入协议传输字段（`url` 按 `RESUME_PROTOCOL_URL > AGENT_PROTOCOL_URL` 解析，headers 合并 `PROTOCOL_API_KEY`）。
6. 工具运行期错误统一 `ToolException` → ToolMessage，不再炸 run；守卫失败（越界/坏文件）返回结构化 `status:"failed"`。

## Resume 数据流

### Resume 解析（异步注册）

```mermaid
flowchart LR
    Request["AG-UI request"] --> Supervisor["Supervisor"]
    Supervisor --> AsyncParser["resume-async-pdf-parse"]
    AsyncParser --> Proto["resume-agent-server run<br/>(assistant_id=resume.pdf_parse)"]
    Proto --> PDFGraph["resume.pdf_parse handler<br/>(PDF LangGraph)"]
    PDFGraph --> Check["文件 / PDF 校验"]
    Check --> Extract["文本抽取或 OCR"]
    Extract --> Structure["结构化输出 + Resume schema/业务校验"]
    Structure -->|有效| Repository["MCPResumeRepository"]
    Structure -->|无效| Review["needs_review / failed（不入库）"]
    Repository --> MCP["resume-mcp /mcp"]
  #
```

- 简历解析通过 `resume.pdf_parse` 独立协议服务器的 handler 运行；`needs_review` 与守卫失败均以结构化结果返回，不落库、不抛穿 Supervisor。
- 解析输入来自共享目录，Compose 中 app 与 resume-agent-server 只读挂载；路径越界会被 `check_file` 拒绝。

### 检索与持久化边界

- 默认注册的 resume 为异步-only，不向 Supervisor 暴露同步 Agent 或 MCP 搜索/CRUD 工具；后台解析图通过 `MCPResumeRepository` 经 MCP 服务访问候选人数据，不直连业务表。
- `subagents/resume/mcp/store.py` 是简历业务数据唯一的 PostgreSQL 读写边界（运行在 resume-mcp 独立进程内）。
- resume 的 MCP client 由 PDF workflow 的 `MCPResumeRepository` 通过 `langchain.mcp.MCPAdapter` 访问；连接声明为 `MCPConfig`，URL 取 `RESUME_MCP_URL`，指向 LiteLLM 代理，LiteLLM 上游路由到独立的 resume MCP 服务（`config/litellm/config.yaml` 的 `mcp_servers.resume_mcp`）。

## 异步后台任务（Agent Protocol）

| 项 | 说明 |
| --- | --- |
| 提交 | Supervisor 调用 resume 异步 subagent（`start_async_task` 等工具由 deepagents `AsyncSubAgentMiddleware` 注入）。 |
| 执行 | 每个业务一个独立协议服务器进程：入口模块直接实例化本业务 `SubagentServer`（如 `python -m compony_agents.protocol_server.servers.resume_pdf_parse`），`assistant_id` 必须等于该 `graph_id`，`asyncio.create_task` 真取消。 |
| 状态 | `pending → running → success/error/cancelled`，落 `agent_platform.protocol_threads`（messages/values）与 `protocol_runs`。 |
| 语义 | run 由协议服务器进程承载，与 API 请求生命周期解耦；重启后 thread/run 状态可查（执行本身不自动重放，at-most-once per run）。 |
| 部署 | 每个业务一个独立协议服务器进程/Compose 服务块（如 `resume-agent-server`）；新增业务复制服务块、提供独立入口模块并在 `SERVERS` 登记即可。 |

与官方关系：这是 deepagents `AsyncSubAgent` 契约的**自托管实现**（对齐官方 `examples/async-subagent-server`，持久化换用 PostgreSQL），不是 LangGraph Platform 商业服务器；`langgraph.json` 不需要。

## 服务与网络

```mermaid
flowchart LR
    Client["Client"] -->|"AG-UI :8000"| App["app"]
    Client -->|"Agent Protocol :2024"| Proto["resume-agent-server"]
    App -->|"Model API / MCP"| LiteLLM["litellm :4000"]
    Proto -->|"Model API / MCP"| LiteLLM
    LiteLLM -->|"MCP HTTP"| MCP["resume-mcp :8002"]
    App --> StateDB[("PostgreSQL: agent_platform")]
    Proto --> StateDB
    MCP --> ResumeDB[("PostgreSQL: resumes")]
```

Compose 角色：`app`（AG-UI/FastAPI）、`<biz>-agent-server`（如 `resume-agent-server`，每业务一个协议服务器进程）、每业务独立的 MCP 服务（如 `resume-mcp`，与 app 同镜像）、`litellm`（模型 + MCP 代理）、`postgres`（两逻辑库单实例，端口仅绑定宿主机 loopback）。

网关/协议服务器自身无业务鉴权，依赖 Compose 内部网络与 LiteLLM 代理层鉴权（`x-litellm-api-key`）；协议服务器可选启用 `PROTOCOL_API_KEY`。生产部署应替换本地凭据并按组织要求保护简历与任务数据。

## 持久化

同一 PostgreSQL 实例两个逻辑库：`agent_platform` 保存 LangGraph checkpoint、长期 Store 与 `protocol_threads/protocol_runs`；`resumes` 保存简历业务记录。`DATABASE_URL` 显式留空时 checkpoint/Store 回退进程内实现（重启不保留）。

新增业务的目录布局、声明面和注册过程以[新增业务 Subagent 指南](./add-business.md)为准；各服务端点契约见[接口文档](./api/README.md)。
