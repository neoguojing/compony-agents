# 系统架构

本文说明组件边界、运行时装配和主要数据流，不包含启动命令或新增 Domain 的逐步操作。操作见[开发指南](../develop.md)，扩展步骤见[新增 Domain 指南](./adding-domain.md)。

## 系统边界

```mermaid
flowchart TB
    Client["AG-UI Client"] --> API["FastAPI / AG-UI"]
    API --> Main["Main Agent / Supervisor"]
    Main --> Resume["resume Domain Agent"]
    Resume --> Parser["PDF / batch compiled subagents"]
    Parser --> MCPClient["Resume MCP tool"]
    Resume --> MCPClient
    MCPClient --> LiteLLM["LiteLLM proxy"]
    LiteLLM --> ResumeMCP["resume-mcp service"]
    ResumeMCP --> ResumeDB[("PostgreSQL: resumes<br/>resume records")]
    Main --> State[("PostgreSQL: agent_platform<br/>checkpoint / Store / agent_tasks")]
    Worker --> State
    Worker --> Parser
    Worker --> LiteLLM
    PDF["Shared PDF directory"] --> Parser
```

当前唯一启用的真实业务领域是 `resume`。Main Agent 是面向用户的协调者；它负责选择领域、委派和汇总，不包含简历业务实现。

| 层 | 职责 |
| --- | --- |
| `api.py`, `agui.py` | 暴露 FastAPI 与 AG-UI 接入，创建 Main Agent graph。 |
| `agents/` | 通用 Supervisor、Domain Agent runtime、memory 和 MCP 工具装配。 |
| `config/modules/` | 声明部署启用的模块、领域、MCP allowlist、同步 workflow 和后台 workflow。 |
| `config/domains/` | Agent instructions、独立 Skill 和 prompt-only subagent 指令；不放 Python 业务逻辑。 |
| `domains/` | 领域业务代码、Schema、验证逻辑、compiled LangGraph 和 repository adapter。 |
| `mcp_servers/` | 可独立部署的 MCP server 及其业务存储适配器。 |
| `platform/`, `workers/` | 模块/workflow allowlist、共享 PostgreSQL state、持久任务队列和 Worker 执行循环。 |

## Agent 组装与隔离

1. `ENABLED_MODULES` 选择启用模块；`*` 选择所有标记为 enabled 的 manifest。Manifest 是声明数据，不允许动态导入 Python。
2. 每个启用模块的 `agent_domain` 对应一个领域 Agent。运行时加载其 `agent.md`、Skill 和 prompt-only 子 Agent，再将领域 Agent 注册给 Main Agent。
3. 领域工具按模块装配：Python 工具使用 `domains/registry.py` 中显式注册的 factory；memory 由 `memory_enabled` 控制；MCP 工具由 `mcp_tools` 中的 server/tool allowlist 限定。
4. `AGUI_AGENT_DOMAIN` 只提示 Main Agent 优先考虑哪个已启用领域，不会启用模块。
5. 同名工具、未知领域、未注册 workflow 和配置不匹配均在装配期显式报错。

Skill 是领域 Agent 的独立指令资源，不是可执行 Python；memory skill 描述何时如何使用 memory tool。持久 memory tool 使用 Store 按 module 和 owner namespace 隔离；本地 `AGENTS.md` 是静态 Agent 指导文件，与持久化事实不同。

## Resume 流程

### 解析

```mermaid
flowchart LR
    Request["resume Domain"] --> ParserAgent["resume_parser"]
    Request --> BatchAgent["resume_batch_parser"]
    ParserAgent --> PDFGraph["PDF LangGraph"]
    BatchAgent --> Fanout["LangGraph Send fan-out"]
    Fanout --> PDFGraph
    PDFGraph --> Check["文件 / PDF 校验"]
    Check --> Extract["文本抽取或 OCR"]
    Extract --> Structure["结构化输出 + Resume schema/业务校验"]
    Structure -->|有效| Repository["MCPResumeRepository"]
    Structure -->|无效| Review["needs_review"]
    Repository --> MCP["resume-mcp"]
    MCP --> DB[("PostgreSQL resumes")]
```

单份和批量解析子 Agent 都嵌套在 resume Domain 下，不是 Supervisor 的平级业务领域。PDF 图负责校验输入、抽取文字/OCR、结构化和业务校验；仅有效结果可经 `MCPResumeRepository` 请求 MCP 保存。解析输入来自共享文件目录，Compose 中 app/worker 对该目录只读挂载。

批量解析通过项目自定义的 LangGraph `Send` fan-out，每次最多 100 项、并发最多 4 项，逐项返回成功或失败。它不是 DeepAgents Dynamic Subagents 文档中的 Interpreter `task()` 功能。

### 检索与持久化边界

- resume Domain 通过其 MCP tool allowlist 调用 `search_resumes` 等工具；Agent 不直接连接简历业务表。
- `mcp_servers/resumes/store.py` 是简历业务数据的 PostgreSQL 读写边界，MCP server 负责最终验证及存储。
- LiteLLM 同时代理模型 API 和 resume MCP HTTP endpoint；MCP client 的服务 URL/header 由 `config/mcp/servers.toml` 配置，LiteLLM 上游路由位于 `config/litellm/config.yaml`。
- 同一 PostgreSQL 实例包含两个逻辑数据库：`agent_platform` 保存 LangGraph checkpoint、long-term Store 和 `agent_tasks`；`resumes` 保存简历业务记录。默认 `DATABASE_URL` 指向 `agent_platform`；只有显式留空时，checkpoint/Store 才使用进程内实现，重启不保留。resume MCP 使用 `RESUME_DATABASE_URL` 指向 `resumes`。

## 持久后台任务

`workflows` 和 `background_workflows` 表达不同运行入口：

| 入口 | 作用 | 注册位置 |
| --- | --- | --- |
| `workflows` | 当前 Agent graph 内同步调用的 compiled Domain subagent。 | `platform/registry.py` allowlist 与 `domains/registry.py` Domain factory。 |
| `background_workflows` | 提交后由独立 Worker 在 API 请求之外执行的 durable task。 | `platform/registry.py` allowlist 与 `domains/registry.py` handler factory。 |

resume 的 PDF 和 batch workflow 同时支持这两种入口。后台提交工具将 owner-scoped 任务写入 PostgreSQL 后返回 task ID；Worker 使用数据库 lease/heartbeat 领取并执行，结果或失败状态写回队列。其至少一次执行语义意味着外部副作用应设计为幂等。

项目的 PostgreSQL queue/Worker 是自建机制，不等同于 DeepAgents [Async Subagents](https://docs.langchain.com/oss/python/deepagents/async-subagents) 的 `AsyncSubAgent` + Agent Protocol server/graph。当前也未启用官方 Async Subagents 部署。

## 服务与网络

```mermaid
flowchart LR
    Client["Client"] -->|"AG-UI :8000"| App["app"]
    App -->|"Model API / MCP"| LiteLLM["litellm :4000"]
    Worker["worker"] -->|"Model API / MCP"| LiteLLM
    LiteLLM -->|"MCP HTTP"| MCP["resume-mcp :8002"]
    App --> StateDB[("PostgreSQL: agent_platform")]
    Worker --> StateDB
    MCP --> ResumeDB[("PostgreSQL: resumes")]
```

Compose 将 API、模型代理和 MCP 按职责拆分；两个逻辑数据库共享同一个 PostgreSQL 服务和凭据。`resume-mcp` 通过 LiteLLM 接收 MCP 请求，并连接 `resumes` 读写简历记录；app/worker 连接 `agent_platform` 保存平台 state 和任务队列。简历业务读写路径收敛在 MCP store，而不是由 Agent runtime 直接查表。Compose 网络不提供数据库级隔离；需要更强隔离时应配置独立角色/权限或独立 PostgreSQL 实例。PostgreSQL 不发布宿主机端口。生产部署应替换本地开发凭据，并按组织要求保护简历、memory 和任务数据。

新增领域的目录布局、配置和注册过程以[新增 Domain 指南](./adding-domain.md)为准。
