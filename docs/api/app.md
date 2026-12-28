# app 服务接口（FastAPI + AG-UI）

来源：`src/compony_agents/api.py`、`src/compony_agents/agui.py`。基础地址：本机 `http://localhost:${APP_PORT:-8000}`；Compose 网络内 `http://app:8000`。

> 本服务的机器可读契约由代码自动生成：[`openapi.json`](./openapi.json) 与 [`fastapi.md`](./fastapi.md)（`make api-docs` 重新生成）。以下为生成物不覆盖的运行时语义。

## 端点总览

| 方法 | 路径 | 认证 | 说明 |
| --- | --- | --- | --- |
| POST | `/agent` | 可选 Bearer | AG-UI 主 Agent 运行端点，SSE 事件流 |
| GET | `/agent/health` | 无 | AG-UI 适配器自带健康探测 |
| GET | `/healthz` | 无 | 存活检查；不触发模型调用、不探测数据库 |
| GET | `/agents` | 无 | 业务 / 同步 subagent / skills / async_subagents 发现结果 |
| GET | `/docs` / `/openapi.json` | 无 | FastAPI 运行时 Swagger UI / schema |

> 旧 `/modules`、manifest、领域偏好（domain）机制已移除；业务声明由 `subagents/registry.py` 中注册的 `Business` 实例提供。

## 认证与 CORS

- `AGUI_API_KEY` 非空时，仅 `/agent` 路径要求 `Authorization: Bearer <AGUI_API_KEY>`（恒定时间比较），失败返回 `401 {"detail": "Invalid AG-UI bearer token"}`；`OPTIONS` 预检放行。未配置则该端点无认证——部署环境必须设置。
- CORS 由 `AGUI_ALLOWED_ORIGINS` 控制（默认 `http://localhost:4173`），允许方法 `GET/POST/OPTIONS`，允许头 `Authorization/Content-Type/Accept`。

## POST /agent — AG-UI 运行端点

请求体为 AG-UI `RunAgentInput`（字段详见 [`fastapi.md`](./fastapi.md) 数据模型 `RunAgentInput`）：

```json
{
  "threadId": "local-thread-1",
  "runId": "local-run-1",
  "messages": [{"id": "user-1", "role": "user", "content": "你好"}],
  "tools": [],
  "context": [],
  "state": {},
  "forwardedProps": {}
}
```

- `Accept: text/event-stream`，响应为 AG-UI 标准 SSE 事件流（run 生命周期、文本增量、工具调用、状态快照等），由 `ag-ui-langgraph` 适配器映射主 Agent 的 LangGraph 事件。
- 会话状态按 `threadId` 经 PostgreSQL `AsyncPostgresSaver` checkpoint 持久化，同 `threadId` 续聊可恢复；`DATABASE_URL` 置空时为进程内存储。
- 长任务通过 deepagents 原生 `start_async_task`/`check_async_task` 等工具提交到对应 async subagent 的 Agent Protocol server（见 [agent-protocol.md](./agent-protocol.md)）；thread/checkpoint 仍按 `threadId` 归集。

curl smoke test（完整场景见 [PDF 测试指南](../testing-pdf.md)）：

```bash
curl -N http://localhost:8000/agent \
  -H 'Accept: text/event-stream' -H 'Content-Type: application/json' \
  --data '{"threadId":"t1","runId":"r1","messages":[{"id":"m1","role":"user","content":"你好"}],"tools":[],"context":[]}'
```

## 运维端点响应示例

`GET /healthz` → `{"status":"ok"}`。

`GET /agents` 返回：

```json
{
  "agents": [{"business": "talent", "subagents": ["advisor"], "skills": ["/skills/advisor/"]}],
  "async_subagents": {"resume": ["resume-async-pdf-parse"]},
  "registered_businesses": ["resume"]
}
```

- `agents` 只列出启用集合中**同步注册**的业务：`business` 为业务 id，`subagents` 为其同步 `SubAgent`/`CompiledSubAgent` 名称列表，`skills` 为这些 subagent 声明的 skills 去重列表。
- `async_subagents` 为每个启用业务登记的异步 subagent 名称；`registered_businesses` 为注册表中全部业务 id（未按 `ENABLED_SUBAGENTS` 过滤）。

## 启动依赖

- lifespan 阶段连接 `DATABASE_URL` 并初始化 PostgreSQL checkpointer / LangGraph Store；数据库不可达则启动报 `RuntimeError`。`DATABASE_URL` 置空时跳过并回退进程内存储。
- Supervisor 组装阶段由 `BusinessRegistry` 校验各业务声明（同步/异步互斥、subagent 名称唯一、`graph_id` 命名空间），校验失败启动即报错。
- `/agent` 端点在导入 `api.py` 时通过 `create_agui_agent()` 组装 Supervisor graph（`ENABLED_SUBAGENTS` 筛选各业务 subagents）。
