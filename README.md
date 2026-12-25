# compony-agents

基于 LangGraph 和 DeepAgents 的多领域 Agent 服务。Main Agent 负责理解请求并调度已启用的业务 Domain；当前真实业务 Domain 为 `resume`，支持简历解析、入库和检索。

```text
AG-UI Client → FastAPI → Main Agent / Supervisor → resume Domain
                                               ├─ PDF LangGraph → resume MCP → DB: resumes
                                               └─ MCP search_resumes ────────┘
                      └─ checkpoint / memory / task queue → DB: agent_platform
```

两个逻辑数据库由同一 PostgreSQL 实例承载：Agent 平台数据使用 `agent_platform`，resume MCP 独占简历业务库 `resumes`。

## 快速启动

需要 Docker Compose v2。默认 LiteLLM 模型使用宿主机 Ollama 的 `qwen3.8:27b`；启动前需准备好 Ollama 和该模型。PostgreSQL 默认用户名/密码为 `admin`/`123456`，仅供本地开发，不能用于共享或部署环境。其他模型配置和本机源码运行方式见[开发指南](./develop.md)。

```bash
cp .env.example .env
docker compose up --build -d
```

等待服务健康后验证 API：

```bash
curl -fsS http://localhost:8000/healthz
curl -fsS http://localhost:8000/agents
```

`/healthz` 只检查服务状态，不会触发模型调用。全栈服务、端到端简历流程、AG-UI 调用和测试方式见[开发指南](./develop.md)。

## 验证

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

- [开发指南](./docs/develop.md)：环境变量、本地/Compose 启动、AG-UI smoke test、测试和 CI。
- [系统架构](./docs/architecture.md)：运行时、目录边界、简历数据流、MCP 和持久化。
- [新增业务 Domain](./docs/adding-domain.md)：以 resume 为例的目录、代码、配置和注册步骤。
- [接口文档](./docs/api/README.md)：按服务（app / worker / resume-mcp / litellm / postgres）整理的端点与工具契约；FastAPI 部分由 `make api-docs` 自动生成。
