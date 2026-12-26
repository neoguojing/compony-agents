# compony-agents

基于 LangGraph 和 DeepAgents 的多业务 Agent 平台。Main Agent（Supervisor）负责理解请求并调度已注册的业务 subagent；当前真实业务为 `resume`，支持简历解析、入库和检索。

```text
AG-UI Client → FastAPI(app) → Supervisor (deepagents create_deep_agent)
   ├── 同步: resume 业务 Agent（prompt/skills/memory + 内部 LangGraph workflow）
   │        └─ PDF workflow → resume MCP（网关）→ DB: resumes
   ├── 异步: AsyncSubAgent → agent-server（Agent Protocol, 每业务一实例）
   └── checkpoint / memory → DB: agent_platform

MCP:  每业务一个独立 FastMCP 服务，LiteLLM 按业务配 mcp_servers 上游
模型: 一律经 LiteLLM(/v1)，默认别名 qwen-27b → 宿主机 Ollama
```

两个逻辑数据库由同一 PostgreSQL 实例承载：Agent 平台数据使用 `agent_platform`（checkpoint/Store/protocol threads+runs），resume 业务独占简历库 `resumes`（仅 MCP 网关内的 resume server 读写）。

## 快速启动

需要 Docker Compose v2。默认 LiteLLM 模型使用宿主机 Ollama 的 `qwen3.8:27b`；启动前需准备好 Ollama 和该模型。PostgreSQL 默认用户名/密码为 `admin`/`123456`，仅供本地开发，不能用于共享或部署环境。其他模型配置和本机源码运行方式见[开发指南](./docs/develop.md)。

```bash
cp .env.example .env
docker compose up --build -d
```

等待服务健康后验证 API：

```bash
curl -fsS http://localhost:8000/healthz
curl -fsS http://localhost:8000/agents   # 业务 Agent、workflow、async subagents
curl -fsS http://localhost:2024/ok       # resume 业务的 Agent Protocol server
curl -fsS http://localhost:8002/ok       # MCP 网关（需经 compose 网络或调整端口映射）
```

`/healthz` 只检查服务状态，不会触发模型调用。全栈服务、端到端简历流程、AG-UI 调用和测试方式见[开发指南](./docs/develop.md)。

## 验证

```bash
make check
```

本地 API、Compose 全栈和测试配置见[开发指南](./docs/develop.md)；其余 Makefile 命令可通过 `make help` 查看。

## 代码导航

```text
src/compony_agents/
├── agents/           # Supervisor 组装、领域 runtime、memory/MCP/护栏装配
├── subagents/        # 业务目录：每业务一目录，代码+prompt+skills+MCP 声明全自包含
│   ├── registry.py   # 业务注册表（代码即注册，无 manifest 动态加载）
│   └── resume/       # agent.md、skills/、business.py（含 MCP 声明）、mcp/、pdf_parser/…
├── protocol_server/  # Agent Protocol server（每业务一实例，托管异步 subagent 运行）
├── persistence.py    # 共享 PostgreSQL 资源（checkpointer/store/池）
├── config/           # memory 说明等非业务资源
├── api.py            # FastAPI endpoints
└── agui.py           # AG-UI 接入
```

## 文档入口

- [开发指南](./docs/develop.md)：环境变量、本地/Compose 启动、AG-UI smoke test、测试和 CI。
- [系统架构](./docs/architecture.md)：运行时装配、业务目录规范、数据流、MCP 网关、协议服务器和持久化。
- [新增业务 Subagent](./docs/add-business.md)：以 resume 为例的目录、代码、配置和注册步骤。
- [Subagent 注册流程](./docs/subagent-registration.md)：business.py 声明面 → 注册表 → Supervisor 装配（代码走读）。
- [协议服务器部署](./docs/protocol-server-guide.md)：新业务如何获得自己的 Agent Protocol 实例。
- [业务 MCP 构建](./docs/mcp-server-guide.md)：新业务如何建独立 MCP 服务并接线 LiteLLM。
- [接口文档](./docs/api/README.md)：按服务（app / agent-server / 业务 MCP / litellm / postgres）整理的端点与工具契约；FastAPI 部分由 `make api-docs` 自动生成。
