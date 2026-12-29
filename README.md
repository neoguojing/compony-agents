# compony-agents

基于 LangGraph 和 DeepAgents 的多业务 Agent 平台。Main Agent（Supervisor）负责理解请求并调度已注册的业务 subagent；当前真实业务 `resume` 采用异步注册，提供简历解析后台任务。

```text
AG-UI Client → FastAPI(app) → Supervisor (deepagents create_deep_agent)
   ├── 异步: resume AsyncSubAgent → resume-agent-server（Agent Protocol，每业务独立进程）
   │        └─ PDF workflow → resume MCP（网关）→ DB: resumes
   └── checkpoint / Store → DB: agent_platform

MCP:  每业务一个独立 FastMCP 服务，LiteLLM 按业务配 mcp_servers 上游
模型: 一律经 LiteLLM(/v1)，默认别名 qwen-27b → 宿主机 Ollama
```

每个业务选择同步 subagent 或异步 AsyncSubAgent 注册，不会同时暴露两种委派入口。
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
curl -fsS http://localhost:8000/agents   # 业务、同步 subagents、skills、async_subagents
curl -fsS http://localhost:2024/ok       # resume-agent-server（resume.pdf_parse 协议服务器）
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
├── main_agent.py     # Supervisor 组装
├── model.py          # ChatOpenAI 客户端工厂（API 与协议服务器共用）
├── middleware.py     # 主 Agent 日志 middleware（打印完整 prompt 与模型返回）
├── subagents/        # 业务目录：每业务一目录，代码+prompt+skills+MCP 服务端自包含
│   ├── business.py   # Business 基类（原生 subagent 声明白）
│   ├── registry.py   # BusinessRegistry 工厂（实例化/筛选/校验/聚合 + 协议传输解析）
│   └── resume/       # business.py（同步/异步 Business 示例）、mcp/、pdf_parser/…
├── protocol_server/  # Agent Protocol 公共框架 + 每业务独立 server 进程（servers/）
├── persistence.py    # 共享 PostgreSQL 资源（checkpointer/store/池）
├── settings.py       # 分类显式的类型化配置（带默认值/注释，见 docs/configuration.md）
├── api.py            # FastAPI endpoints
└── agui.py           # AG-UI 接入
```

## 文档入口

- [开发指南](./docs/develop.md)：本地/Compose 启动、AG-UI smoke test、测试和 CI。
- [配置说明](./docs/configuration.md)：配置读取方式、分类环境变量表、默认值与修改示例。
- [系统架构](./docs/architecture.md)：运行时装配、业务目录规范、数据流、MCP 网关、协议服务器和持久化。
- [新增业务 Subagent](./docs/add-business.md)：以 resume 为例的目录、代码、配置和注册步骤。
- [Subagent 注册流程](./docs/subagent-registration.md)：Business 子类声明面 → 注册表 → Supervisor 装配（代码走读）。
- [Resume 协议服务器](./docs/protocol-server-guide.md)：resume.pdf_parse 的 Agent Protocol 实例部署与测试脚本。
- [Resume MCP 服务](./docs/mcp-server-guide.md)：resume-mcp 独立部署、LiteLLM 接线与 CRUD 测试脚本。
- [接口文档](./docs/api/README.md)：按服务（app / 每业务协议服务器 / 业务 MCP / litellm / postgres）整理的端点与工具契约；FastAPI 部分由 `make api-docs` 自动生成。
