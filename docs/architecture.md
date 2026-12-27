# 系统架构

本文说明组件边界、运行时装配和主要数据流，不包含启动命令或新增业务的逐步操作。操作见[开发指南](./develop.md)，扩展步骤见[新增业务 Subagent 指南](./add-business.md)。

## Subagent 自注册与发现流程

平台没有中央注册服务；"注册"发生在代码里（构建期），"发现"发生在装配期（进程启动）与运行期（委派）。完整时序：

```mermaid
sequenceDiagram
    participant Dev as 开发者
    participant Reg as subagents/registry.py
    participant Sup as create_main_graph(app 启动)
    participant Disc as agents/registry + runtime
    participant Deep as create_deep_agent
    participant LLM as Supervisor(LLM)
    Dev->>Reg: ① 加一行 BUSINESSES["talent"]=business(显式,无动态导入)
    Sup->>Reg: ② enabled_businesses(settings) 按 ENABLED_SUBAGENTS 过滤
    Sup->>Disc: ③ discover_agents(agent_config_dir) 扫 subagents/*/agent.md
    Disc-->>Sup: AgentDefinition(domain, instructions, skills, subagents)
    Sup->>Sup: ④ 同步业务: tools + workflow_subagents → 领域 Agent
    Sup->>Sup: ⑤ 异步业务: async_subagents(settings) → AsyncSubAgent
    Sup->>Deep: ⑥ create_deep_agent(subagents=[*sync domains, *additional, *async])
    Deep-->>Deep: ⑦ 按业务选择一种注册面：同步 task 或异步 middleware 五工具
    LLM->>LLM: ⑧ 运行期按 description 委派
```

各步骤的代码落点（resume 实例）：

| 步 | 位置 | 关键行为 |
| --- | --- | --- |
| ① 注册 | `subagents/registry.py` | `BUSINESSES = {NAME: module}`；唯一手工改动点，未知/禁用 id 装配期即报错 |
| ② 启用过滤 | `enabled_businesses(settings)` | `ENABLED_SUBAGENTS="resume,talent"` 或 `*`；同时作为 `GET /agents` 的发现结果 |
| ③ prompt 发现 | `agents/registry.py:discover_agents` | 只为同步业务装配 `subagents/<biz>/agent.md`、skills 与 prompt-only 子 Agent |
| ④ 同步装配 | `business.tools()` + `business.workflow_subagents()` | 同步业务构造领域 Agent 及嵌套 compiled subagents |
| ⑤ 异步装配 | `business.async_subagents()` | 异步业务产生 deepagents 原生 `{name, description, graph_id, url}`；由 carrier 承载 |
| ⑥⑦ 组装 | `agents/main_agent.py:create_main_graph` → `create_deep_agent` | 同一业务不能同时进入同步域与异步任务列表；名字全局查重 |
| ⑧ 运行期路由 | Supervisor LLM | 同步业务走 `task`；异步业务走 `start_async_task` |

发现语义要点：

- **声明与宿主分离**：`business.py` 声明能力与执行模式；一个业务只能注册为同步领域 Agent，或异步 carrier 任务，不会重复曝光两种入口。
- **失败前置**：目录名 ≠ `NAME`、缺 surface 成员、子 Agent 重名、未知业务 id——全部在 ①-⑧ 装配期报错（有契约测试遍历断言），不会拖到运行期。
- **可观测**：装配结果通过 `GET /agents` 暴露（domain/skills/subagents/async_subagents/registered_businesses），部署后可直接核对发现是否符合预期。
- **隔离**：领域工具/技能/记忆命名空间按 `NAME` 隔离；Supervisor 看不到领域内部工具，业务之间互不 import。

详细逐步指南：[subagent-registration.md](./subagent-registration.md) · [protocol-server-guide.md](./protocol-server-guide.md) · [mcp-server-guide.md](./mcp-server-guide.md)

## 系统边界

```mermaid
flowchart TB
    Client["AG-UI Client"] --> API["FastAPI / AG-UI"]
    API --> Main["Supervisor (create_deep_agent)"]
    Main -.->|"start/check/cancel_async_task"| Proto["agent-server<br/>(Agent Protocol, 每业务一实例)"]
    Main --> AsyncResume["resume-async-pdf-parse<br/>resume-async-batch-parse"]
    Proto --> Graphs["resume task handlers"]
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

当前唯一注册的真实业务是 `resume`，并且只注册为异步业务；Supervisor 不挂载同步 `resume` 领域 Agent。Supervisor 是面向用户的协调者，不包含业务实现；平台支持 deepagents 原生同步 `SubAgent/CompiledSubAgent` 与异步 `AsyncSubAgent`，但每个业务只能选择一种注册方式。

## 分层职责

| 层 | 职责 |
| --- | --- |
| `api.py`, `agui.py` | FastAPI 与 AG-UI 接入；创建 Supervisor graph（AG-UI 运行注入 `AGENT_RECURSION_LIMIT`）。 |
| `agents/` | Supervisor 组装、领域 runtime（agent.md/skills/memory 挂载）、MCP client 聚合、工具调用护栏（guardrails）。 |
| `subagents/` | **业务自包含目录**：`registry.py` 代码注册表 + 每业务一个目录（`business.py` 声明面、`agent.md`、`skills/`、`mcp/` server、领域代码与 LangGraph）。 |
| `subagents/<biz>/mcp/` | 每业务独立的 MCP 服务（FastMCP + 业务 store），独立进程/独立 compose 服务部署，LiteLLM 按业务配上游。 |
| `protocol_server/` | 自托管 Agent Protocol server：每实例由 `PROTOCOL_BUSINESSES` 选择托管的异步业务（可单业务或多租户），后台 graph 运行；线程/run 持久化到 `agent_platform`。 |
| `persistence.py` | 共享 PostgreSQL 资源：async checkpointer（Lazy 代理）、Store、连接池生命周期。 |

> 已删除的旧机制：`config/modules` manifest 层、`domains/` 顶层包、独立部署的 `mcp_servers/` 服务、自研 `workers/` + `platform/tasks` 持久队列。后台任务能力由 AsyncSubAgent + agent-server 承担；业务注册由代码注册表承担。

## Agent 组装与隔离

1. `subagents/registry.py.BUSINESSES` 是唯一业务注册点；`ENABLED_SUBAGENTS` 过滤启用集合，未知 id 装配期报错。没有 manifest 动态导入。
2. 同步业务从 `subagents/<biz>/agent.md` 加载领域 instructions，自动挂载 `skills/` 与 prompt-only 子 Agent；异步业务不挂载同步领域 Agent。
3. 同步领域工具由 `business.tools()` 装配；仅注入本领域 Agent。异步任务通过各自 handler 执行，不会因此额外注册一个同步域。
4. 同步 workflow：同步业务的 `business.workflow_subagents()` 返回 compiled 子图，嵌套于领域 Agent（Supervisor → `task` → 领域 → 子图）。
5. 异步 workflow：异步业务的 `business.async_subagents()` 返回 deepagents `AsyncSubAgent` dict（`graph_id` = workflow id，`url` 按 `<BIZ>_PROTOCOL_URL > PROTOCOL_SHARED_URL > AGENT_PROTOCOL_URL`解析）。
6. `AGUI_AGENT_DOMAIN` 只提示优先同步领域，不负责启用业务，也不能选择异步-only 业务。
7. 护栏：`ToolCallLimitMiddleware`（Supervisor：全局 + `start_async_task`/`task` 分工具；同步领域 Agent：全局 + `<server>_mcp` 分工具）；工具运行期错误统一 `ToolException` → ToolMessage，不再炸 run；守卫失败（越界/坏文件）返回结构化 `status:"failed"`。

## Resume 数据流

### Resume 解析（异步注册）

```mermaid
flowchart LR
    Request["AG-UI request"] --> Supervisor["Supervisor"]
    Supervisor --> AsyncParser["resume-async-pdf-parse"]
    Supervisor --> AsyncBatch["resume-async-batch-parse"]
    AsyncParser --> Proto["agent-server run<br/>(assistant_id=workflow id)"]
    AsyncBatch --> Proto
    Proto --> PDFGraph["PDF LangGraph handler"]
    Proto --> Fanout["LangGraph Send fan-out"]
    Fanout --> PDFGraph
    PDFGraph --> Check["文件 / PDF 校验"]
    Check --> Extract["文本抽取或 OCR"]
    Extract --> Structure["结构化输出 + Resume schema/业务校验"]
    Structure -->|有效| Repository["MCPResumeRepository"]
    Structure -->|无效| Review["needs_review / failed（不入库）"]
    Repository --> MCP["resume-mcp /mcp"]
  #
```

- 单份/批量解析通过异步 task handlers 运行；`needs_review` 与守卫失败均以结构化结果返回，不落库、不抛穿 Supervisor。
- 批量 fan-out 是自定义 LangGraph `Send`（≤100 项、并发 4、逐项结果），不是 DeepAgents Interpreter `task()`。
- 解析输入来自共享目录，Compose 中 app 与 agent-server 只读挂载；路径越界会被 `check_file` 拒绝。

### 检索与持久化边界

- resume 为异步-only，不向 Supervisor 暴露同步领域 Agent 或 MCP 搜索/CRUD 工具；后台解析图通过 `MCPResumeRepository` 经 MCP 服务访问候选人数据，不直连业务表。
- `subagents/resume/mcp/store.py` 是简历业务数据唯一的 PostgreSQL 读写边界（运行在 resume-mcp 独立进程内）。
- resume 的 MCP client 由 PDF workflow 的 `MCPResumeRepository` 使用 `RESUME_MCP_URL` 访问；URL 指向 LiteLLM 代理，LiteLLM 上游路由到独立的 resume MCP 服务（`config/litellm/config.yaml` 的 `mcp_servers.resume_mcp`）。

## 异步后台任务（Agent Protocol）

| 项 | 说明 |
| --- | --- |
| 提交 | Supervisor 调用 resume 异步 subagent（`start_async_task` 等工具由 deepagents `AsyncSubAgentMiddleware` 注入）。 |
| 执行 | 业务专属 `agent-server` 进程：`assistant_id` → `business.task_handlers()` 注册的 graph handler，`asyncio.create_task` 真取消。 |
| 状态 | `pending → running → success/error/cancelled`，落 `agent_platform.protocol_threads`（messages/values）与 `protocol_runs`。 |
| 语义 | run 由协议服务器进程承载，与 API 请求生命周期解耦；重启后 thread/run 状态可查（执行本身不自动重放，at-most-once per run）。 |
| 部署 | 每实例可托管一个或多个异步业务（compose `agent-server` + `PROTOCOL_BUSINESSES`）；隔离部署复制服务块即可。 |

与官方关系：这是 deepagents `AsyncSubAgent` 契约的**自托管实现**（对齐官方 `examples/async-subagent-server`，持久化换用 PostgreSQL），不是 LangGraph Platform 商业服务器；`langgraph.json` 不需要。

## 服务与网络

```mermaid
flowchart LR
    Client["Client"] -->|"AG-UI :8000"| App["app"]
    Client -->|"Agent Protocol :2024"| Proto["agent-server"]
    App -->|"Model API / MCP"| LiteLLM["litellm :4000"]
    Proto -->|"Model API / MCP"| LiteLLM
    LiteLLM -->|"MCP HTTP"| MCP["resume-mcp :8002"]
    App --> StateDB[("PostgreSQL: agent_platform")]
    Proto --> StateDB
    BizMCP2 --> ResumeDB[("PostgreSQL: resumes")]
```

Compose 角色：`app`（AG-UI/FastAPI）、`agent-server`（每业务一的协议服务器）、每业务独立的 MCP 服务（如 `resume-mcp`，与 app 同镜像）、`litellm`（模型 + MCP 代理）、`postgres`（两逻辑库单实例，不发布宿主机端口）。

网关/协议服务器自身无业务鉴权，依赖 Compose 内部网络与 LiteLLM 代理层鉴权（`x-litellm-api-key`）；协议服务器可选启用 `PROTOCOL_API_KEY`。生产部署应替换本地凭据并按组织要求保护简历、memory 与任务数据。

## 持久化

同一 PostgreSQL 实例两个逻辑库：`agent_platform` 保存 LangGraph checkpoint、长期 Store 与 `protocol_threads/protocol_runs`；`resumes` 保存简历业务记录。`DATABASE_URL` 显式留空时 checkpoint/Store 回退进程内实现（重启不保留）。

新增业务的目录布局、声明面和注册过程以[新增业务 Subagent 指南](./add-business.md)为准；各服务端点契约见[接口文档](./api/README.md)。
