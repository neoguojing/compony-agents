# 接口文档总览

按 Compose 服务拆分的对外/对内接口说明。服务拓扑和网络边界见[系统架构](../architecture.md)；启动和 smoke test 见[开发指南](../develop.md)；端到端 PDF 验收见 [PDF 测试指南](../testing-pdf.md)。

## 服务与接口一览

| 服务 | 接口类型 | 端口（Compose） | 宿主机可达 | 认证 | 文档 |
| --- | --- | --- | --- | --- | --- |
| `app` | HTTP（FastAPI + AG-UI SSE + 文件上传 + 异步任务回调） | `8000`（`APP_PORT`） | ✅ `${APP_PORT}:8000` | `/agent`、`/files` 可选 `AGUI_API_KEY` Bearer；`/api/webhooks/agent-run` 可选 `PROTOCOL_API_KEY` Bearer | [app.md](./app.md) · 自动生成：[fastapi.md](./fastapi.md) / [openapi.json](./openapi.json) |
| `<biz>-agent-server`（如 `resume-agent-server`，每业务一个独立进程） | Agent Protocol（deepagents AsyncSubAgent 服务端） | 每实例容器内端口由 `RESUME_PROTOCOL_SERVER_PORT` 等业务字段配置，Compose 如 `${RESUME_PROTOCOL_PORT:-2024}:2024` | ✅ | 可选 `PROTOCOL_API_KEY` Bearer | [agent-protocol.md](./agent-protocol.md) |
| `<biz>-mcp`（如 `resume-mcp`） | MCP streamable-http，每业务一个独立服务 | `8002`（`expose`，仅内部网络） | ❌（经 LiteLLM 代理访问） | 代理层 `x-litellm-api-key` | [resume-mcp.md](./resume-mcp.md) |
| `litellm` | HTTP（OpenAI 兼容 `/v1` + MCP 代理） | `4000`（`LITELLM_PORT`） | ✅ `${LITELLM_PORT}:4000` | `LITELLM_MASTER_KEY` Bearer | [litellm.md](./litellm.md) |
| `postgres` | PostgreSQL 5432（wire protocol） | `5432` | 仅 loopback `127.0.0.1:5432`（本地开发） | `POSTGRES_USER` / `POSTGRES_PASSWORD` | [postgres.md](./postgres.md) |

> 原 `worker`（自研任务队列）与 `mcp-gateway`（统一网关）均已移除：后台任务由 `AsyncSubAgent` + 每业务独立协议服务器承担，MCP 改为每业务独立服务。

## 调用关系速查

```text
外部客户端
  ├─ app:8000/agent（AG-UI SSE）  → Supervisor → 同步 SubAgent / start_async_task
  ├─ app:8000/files（文件上传 → 业务共享文件目录，返回 file_path）
  ├─ app:8000/api/webhooks/agent-run（协议服务器任务完成回调 → 主 Agent graph ainvoke）
  ├─ app:8000/healthz|/agents（自省）
  ├─ resume-agent-server:2024（Agent Protocol）  # 每业务一个独立进程，托管该业务的异步 graph 运行
  └─ litellm:4000
       ├─ /v1/...（模型调用，app 与各业务协议服务器经此访问 LLM）
       └─ /resume_mcp/mcp（MCP 代理）→ resume-mcp:8002/mcp → PostgreSQL(resumes)

app / 各业务协议服务器 ←→ PostgreSQL(agent_platform: checkpoint/Store/protocol_threads/protocol_runs)
```

## 自动生成文档

`fastapi.md` 与 `openapi.json` 由代码导出（`scripts/gen_api_docs.py`），修改 `api.py`/`agui.py` 的端点、模型或 docstring 后运行 `make api-docs` 重新生成并提交；生成物覆盖 app 服务的 REST 端点与请求/响应模型，AG-UI SSE 事件语义仍由 `app.md` 人工维护。
