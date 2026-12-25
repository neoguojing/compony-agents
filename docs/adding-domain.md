# 新增业务 Domain 指南

本文以现有 `resume` 领域为例，说明新增业务模块时需要增加哪些配置、代码和注册。当前唯一配置并启用的业务领域是 `resume`。

系统按以下层次装配：

```text
AG-UI / API
  └─ Main Agent（Supervisor）
       └─ Domain Agent（prompt + skills + module memory/MCP tools）
            ├─ Prompt-only SubAgent（可选）
            └─ Compiled LangGraph SubAgent（复杂领域流程，可选）
                 └─ Domain MCP Server（需要隔离数据库/服务访问时）
                      └─ Domain Store / external system

可选：Supervisor background task tool → PostgreSQL queue → Worker → domain task handler
```

模块 manifest 负责声明启用边界；Python factory registry 负责显式注册可执行代码。Manifest 不会动态导入 Python。对照代码可看 [架构文档](./architecture.md)。

## 1. 必需配置：模块和领域指令

新增模块 `talent` 时，至少需要这两个文件，目录名、manifest `id` 和 `agent_domain` 建议保持一致：

```text
src/compony_agents/config/
├── modules/talent/module.toml
└── domains/talent/agent.md
```

`module.toml`：

```toml
id = "talent"
version = "1.0.0"
description = "Talent search and candidate management."
enabled = true
agent_domain = "talent"
memory_enabled = true
workflows = []
background_workflows = []
```

`agent.md` 放领域职责、决策边界和委派说明。FastAPI 建立 Supervisor graph 时，模块发现器读取 `module.toml`，领域 runtime 按 `agent_domain` 查找 `config/domains/<agent_domain>/agent.md`，然后把领域 Agent 注册为 Supervisor 的 SubAgent。`GET /modules` 和 `GET /agents` 可用于检查发现结果。

选择模块有两种方式：

- `ENABLED_MODULES=*`：加载 manifest 中 `enabled = true` 的模块。
- `ENABLED_MODULES=talent`：只加载指定模块；未知或禁用模块会显式报错。

`AGUI_AGENT_DOMAIN=talent` 只影响 Supervisor 的优先领域提示，不负责启用模块。它必须指向已启用的领域。若改了默认领域，同步修改 `settings.py`、`.env.example` 和 `compose.yaml` 中的默认值；部署只启用新模块时也可在环境中设置 `ENABLED_MODULES=talent`。

## 2. 独立 Skill、memory 和工具

### Skill 与 prompt

```text
src/compony_agents/config/domains/talent/
├── agent.md
└── skills/
    └── candidate-search/SKILL.md
```

每个 `skills/<name>/SKILL.md` 是独立资源，由所属 domain Agent 自动发现和加载。Skill 提供指令，不应放可执行 Python，也不等于持久化 memory。

### Memory

- 把领域专属的静态指导写在 `.agent-memory/talent/AGENTS.md`；它是 Agent 上下文文件，不是用户记忆数据库。
- `memory_enabled = true` 时 runtime 为该 module 注入 `talent_remember_memory` 和 `talent_recall_memory`。memory namespace 按 module 和 `user_id`/`thread_id` 隔离。
- 默认 `DATABASE_URL` 连接本机 PostgreSQL 的 `agent_platform` 数据库；简历业务数据由 resume MCP 使用 `RESUME_DATABASE_URL` 连接 `resumes`。只有显式清空 `DATABASE_URL` 时，平台 checkpoint/Store 才使用进程内实现，重启不保留。
- 在领域 Skill 中说明可以存什么、不能存什么；不要把密码或不必要的个人敏感信息存入 memory。

resume 的 [recruiter-memory skill](../src/compony_agents/config/domains/resume/skills/recruiter-memory/SKILL.md) 和 module 的 `memory_enabled` 展示了“使用规则”与“持久化能力”分离的做法。

### Python 工具和 MCP 工具

**Python 工具**放在 `src/compony_agents/domains/talent/`，并在 `src/compony_agents/domains/registry.py` 的 `DOMAIN_TOOL_FACTORIES` 注册工厂。工厂只返回该领域的工具；main graph 会按 module ID 将它们注入对应领域 Agent。未注册的 Python 文件不会被自动导入。

**MCP 工具**通过 module manifest 独立配置 allowlist：

```toml
[mcp_tools]
talent = ["search_candidates", "get_candidate"]
```

`talent` 必须对应 `src/compony_agents/config/mcp/servers.toml` 中的 server 名；endpoint/header 和 LiteLLM 上游路由也必须配置。Agent 只拿到 manifest 允许的 tool names。若 MCP 负责数据库访问，应由该 MCP server 调用数据库；Domain Agent/Python 工具不应绕过 MCP 直接访问同一业务表。

若 MCP 需要独立进程或数据库网络边界，再增加：

```text
src/compony_agents/mcp_servers/talent/
├── server.py
└── store.py
docker/talent-mcp/Dockerfile
```

并在 `compose.yaml` 中声明服务、健康检查和最小网络连接。只有新增服务确有隔离需求时才添加这些文件；不需要 MCP 的 domain 不必创建空 MCP server。

## 3. 简单委派和 LangGraph 领域流程

仅需 prompt 委派时，放置 `config/domains/talent/subagents/<name>/agent.md` 即可；runtime 会自动装配 prompt-only 子 Agent。

当一个业务流程需要校验、条件分支、重试、并行或状态汇总时，在领域包实现 LangGraph，并将它包装成 DeepAgents 可调用的本地 compiled subagent：

```text
src/compony_agents/domains/talent/
├── models.py
├── validation.py
├── workflow.py       # StateGraph 和领域节点
└── agent.py          # 构建/包装领域 CompiledSubAgent
```

然后完成显式注册：

1. 在 `platform/registry.py` 的 `WORKFLOW_SUBAGENT_MODULES` 和 `WORKFLOW_SUBAGENTS` 声明 workflow ID、所属 module 和子 Agent 名。
2. 在 `domains/registry.py` 的 `DOMAIN_WORKFLOW_SUBAGENT_FACTORIES` 注册领域 factory。
3. 在 `module.toml` 的 `workflows` 中启用需要挂到领域 Agent 的 workflow ID。
4. 在领域 `agent.md` 说明何时委派给该子 Agent。

`workflows` 表示领域内的 compiled workflow subagents，不等同于后台队列任务。纯同步 LangGraph 流程不需要创建 Worker handler。

### 可选：持久后台任务

若任务需要在 API 请求返回后继续运行，另行接入 PostgreSQL task queue：

1. 在 `module.toml` 的 `background_workflows` 声明允许提交的任务 ID。
2. 在 `platform/registry.py` 的 `WORKFLOW_MODULES` 注册任务归属。
3. 在领域包提供异步 handler factory，并在 `domains/registry.py` 的 `DOMAIN_WORKFLOW_HANDLER_FACTORIES` 注册。
4. Worker 使用通用 `workers/async_tasks.py` 循环领取和运行 handler。

仅当该流程同时需要 supervisor 内同步委派和后台运行时，同一 ID 才同时出现在 `workflows` 与 `background_workflows`。当前 resume 模块两个 PDF workflow 都同时支持这两种入口。

## 4. Resume 实际落点

当前简历业务的组成如下：

| 层 | Resume 实现 |
| --- | --- |
| 模块启停和工具白名单 | `config/modules/resume/module.toml` |
| Domain prompt 与独立技能 | `config/domains/resume/agent.md`、`config/domains/resume/skills/` |
| Domain compiled subagents | `domains/resume/agent.py`、`domains/registry.py` |
| PDF 流程、Schema 与验证 | `domains/pdf_parser/workflow.py`、`domains/resume/parser.py`、`models.py`、`validation.py` |
| MCP client/repository | `domains/resume/mcp_repository.py` |
| MCP 服务和数据库读写 | `mcp_servers/resumes/server.py`、`mcp_servers/resumes/store.py` |
| 后台任务 handler | `domains/resume/tasks.py` |
| 持久数据 | `resume-mcp` 连接 PostgreSQL；Agent 通过 MCP 完成简历保存、查询和检索 |

典型解析路径为 `Supervisor → resume domain → resume_parser → PDF LangGraph → MCPResumeRepository → resume-mcp → PostgreSQL`；检索路径为 `resume domain → resume MCP allowlist/search_resumes → resume-mcp → PostgreSQL`。

## 5. DeepAgents 子 Agent 语义

本项目的领域和 PDF parser 子 Agent 是 DeepAgents `SubAgent`/`CompiledSubAgent`：它们在当前 graph 内本地执行，Supervisor/父 Agent 等待调用结果。

- [DeepAgents Dynamic Subagents](https://docs.langchain.com/oss/python/deepagents/dynamic-subagents) 指的是 Interpreter middleware 暴露的 `task()`，由模型生成代码循环并发调度子 Agent；项目的 `create_send_fanout_subagent()` 是自定义 LangGraph `Send` fan-out，不是该官方功能。它用于简历批量解析，提供显式并发/批量上限和逐项结果。
- [DeepAgents Async Subagents](https://docs.langchain.com/oss/python/deepagents/async-subagents) 指通过 `AsyncSubAgent` 对接 Agent Protocol server/graph 的后台 Agent。项目目前的 PostgreSQL task queue/Worker 是自建后台 workflow，不是官方 async-subagent middleware；默认部署没有 Agent Protocol 子 Agent server。

如果未来需要采用官方 Dynamic Subagents，应另行配置 Interpreter middleware 和其依赖；如果需要官方 Async Subagents，则需部署/注册 Agent Protocol graph。不要把这两种能力与本地 LangGraph `Send` 或项目自建 Worker 混称。

## 6. 启动和验证清单

1. 确认模块目录名与 manifest `id` 一致，`agent_domain` 指向存在的 `agent.md`。
2. 确认 `ENABLED_MODULES` 包含该模块，且 `AGUI_AGENT_DOMAIN`（如设置）是启用的领域。
3. 确认 Python tools、compiled workflow factories、MCP server 和 background handlers 都按需注册；不要通过动态导入执行 manifest 内容。
4. 执行 `make check`。
5. 启动 app 后检查 `GET /modules`、`GET /agents`；调用 Agent 验证一次实际领域操作。
6. 新增 MCP/Compose 服务时执行 `docker compose config --quiet` 并构建相关镜像；需要验证真实数据库行为时运行相应 PostgreSQL 集成测试。

