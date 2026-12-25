# 接口文档总览

按 Compose 服务拆分的对外/对内接口说明。服务拓扑和网络边界见[系统架构](../architecture.md)；启动和 smoke test 见[开发指南](../develop.md)；端到端 PDF 验收见 [PDF 测试指南](../testing-pdf.md)。

## 服务与接口一览

| 服务 | 接口类型 | 端口（Compose） | 宿主机可达 | 认证 | 文档 |
| --- | --- | --- | --- | --- | --- |
| `app` | HTTP（FastAPI + AG-UI SSE） | `8000`（`APP_PORT`） | ✅ `${APP_PORT}:8000` | `/agent` 可选 `AGUI_API_KEY` Bearer | [app.md](./app.md) · 自动生成：[fastapi.md](./fastapi.md) / [openapi.json](./openapi.json) |
| `worker` | 无 HTTP；PostgreSQL 任务队列 + Supervisor 工具 | — | ❌ | 队列按 owner（user_id/thread_id）隔离 | [worker.md](./worker.md) |
| `resume-mcp` | MCP streamable-http | `8002`（`expose`，仅内部网络） | ❌（经 LiteLLM 代理访问） | 代理层 `x-litellm-api-key` | [resume-mcp.md](./resume-mcp.md) |
| `litellm` | HTTP（OpenAI 兼容 `/v1` + MCP 代理） | `4000`（`LITELLM_PORT`） | ✅ `${LITELLM_PORT}:4000` | `LITELLM_MASTER_KEY` Bearer | [litellm.md](./litellm.md) |
| `postgres` | PostgreSQL 5432（wire protocol） | `5432` | ❌（仅 Compose 内部网络） | `POSTGRES_USER` / `POSTGRES_PASSWORD` | [postgres.md](./postgres.md) |

## 调用关系速查

```text
外部客户端
  ├─ app:8000/agent（AG-UI SSE）      → Supervisor → 领域 SubAgent / 后台任务工具
  ├─ app:8000/healthz|/agents|/modules（运维/自省）
  └─ litellm:4000
       ├─ /v1/...（模型调用，app/worker 经此访问 LLM）
       └─ /resume_mcp/mcp（MCP 代理）→ resume-mcp:8002/mcp → PostgreSQL(resumes)

worker ←→ PostgreSQL(agent_platform.agent_tasks)  # 队列领取与结果写回，无对外端口
```

## 自动生成文档

`fastapi.md` 与 `openapi.json` 由代码导出（`scripts/gen_api_docs.py`），修改 `api.py`/`agui.py` 的端点、模型或 docstring 后运行 `make api-docs` 重新生成并提交；生成物覆盖 app 服务的 REST 端点与请求/响应模型，AG-UI SSE 事件语义仍由 `app.md` 人工维护。
