# 业务协议服务器接口（Agent Protocol，如 `resume-agent-server`）

来源：`src/compony_agents/protocol_server/`。`interface.py`/`server.py` 提供公共接口与通用端点；每个业务拥有独立服务器模块（`protocol_server/servers/<name>.py`，按 `graph_id` 在 `SERVERS` 登记）与独立进程入口（`python -m compony_agents.protocol_server.servers.<name>`），只服务该业务 graph 的后台执行。基础地址：本机 `http://localhost:${RESUME_PROTOCOL_SERVER_PORT:-2024}`（`resume`）；Compose `http://resume-agent-server:2024`（每业务一个服务块/端口）。

## 端点（LangGraph SDK / AsyncSubAgentMiddleware 契约）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/ok` | 存活检查（无需鉴权） |
| POST | `/threads` | 创建 thread（`start_async_task` 前置步骤） |
| POST | `/threads/{thread_id}/runs` | 启动 run；body 含 `assistant_id`、`input.messages`，可选 `multitask_strategy:"interrupt"`、`webhook`、`config` |
| GET | `/threads/{thread_id}/runs/{run_id}` | 轮询 run 状态 `pending→running→success/error/cancelled` |
| GET | `/threads/{thread_id}` | 取 thread；成功后 SDK 读 `values.messages` 末条作为结果 |
| POST | `/threads/{thread_id}/runs/{run_id}/cancel` | 取消（真实取消：cancel asyncio task + 状态落库） |

鉴权：`PROTOCOL_API_KEY` 非空时除 `/ok` 外均需 `Authorization: Bearer <key>`；Supervisor 侧由 `BusinessRegistry` 装配 `AsyncSubAgent` 时自动注入 `Authorization` header。协议服务器回调 webhook 时也会携带 `Authorization: Bearer <PROTOCOL_API_KEY>`（`PROTOCOL_API_KEY` 非空时）。

## assistant_id → 本实例 graph

每个业务进程只托管其 `graph_id`（当前 resume：`resume.pdf_parse`）。请求体 `assistant_id` 必须精确等于该实例的 `graph_id`，否则返回 404（detail 指出本实例托管的 assistant_id）。

输入映射（`extract_user_payload`）：最后一条 user 消息若是 JSON 对象 → 直接作为 graph payload；纯文本 → `{"file_path": <text>}`。路径必须位于 `RESUME_FILE_DIR` 内（PDF workflow 自身校验）。

## Webhook 完成回调

`POST /threads/{thread_id}/runs` 请求体可携带 `webhook` 字段（Supervisor 侧来自
`AsyncSubAgent.webhook`，由 deepagents 的 `runs.create(webhook=...)` 发送）：

```json
{
  "assistant_id": "resume.pdf_parse",
  "input": {"messages": [{"role": "user", "content": "/var/lib/compony-agents/resumes/cv.pdf"}]},
  "webhook": "http://app:8000/api/webhooks/agent-run",
  "config": {"configurable": {"deepagents_parent": {"thread_id": "main-thread-1"}}}
}
```

- 协议服务器从 body 读取 `webhook`（必须是 `http/https` URL，否则 `400` 且不创建 run），
  并读取发起方父 thread id（优先 `config.configurable.deepagents_parent.thread_id`，兼容
  `metadata.parent_thread_id` / `parent_thread_id`）；
- run 到达终态后，以 `application/json` POST 回调：

```json
{
  "event": "agent.run.finished",
  "run_id": "...",
  "thread_id": "...",
  "assistant_id": "resume.pdf_parse",
  "status": "success",
  "result": {"status": "saved", "document_id": "doc-1"},
  "error": null,
  "parent_thread_id": "main-thread-1"
}
```

- `status` 为 `success` / `error` / `cancelled`；`result` 仅成功时非空，`error` 仅失败时非空；
- 回调失败（网络/非 2xx/超时）只记录协议服务器警告日志，不改变已落库的 run 终态
  （回调超时 `WEBHOOK_TIMEOUT_SECONDS = 10` 秒）；
- 回调目标通常为 API 的 `POST /api/webhooks/agent-run`（见 [app.md](./app.md)），该端点
  调用主 Agent graph 的 `ainvoke` 将结果送回主 Agent。

## 持久化

PostgreSQL `agent_platform`（`DATABASE_URL`）中的 `protocol_threads`（messages/values JSONB）与 `protocol_runs`（status/error/assistant_id）。服务启动自动建表。

## 冒烟脚本

仓库自带 `scripts/smoke_protocol_server.py`，完整走完健康检查、创建 thread、提交 run、轮询终态和读取结果：

```bash
uv run python scripts/smoke_protocol_server.py \
  --url http://localhost:2024 \
  --graph-id resume.pdf_parse \
  --content /var/lib/compony-agents/resumes/cv.pdf
# 启用 PROTOCOL_API_KEY 时追加 --api-key "$PROTOCOL_API_KEY"
```

## 手工验证

```bash
TID=$(curl -fsS -X POST http://localhost:2024/threads | python3 -c "import json,sys;print(json.load(sys.stdin)['thread_id'])")
curl -fsS -X POST http://localhost:2024/threads/$TID/runs -H 'Content-Type: application/json' \
  -d '{"assistant_id":"resume.pdf_parse","input":{"messages":[{"role":"user","content":"/var/lib/compony-agents/resumes/cv.pdf"}]}}'
# 轮询: GET /threads/$TID/runs/<run_id> ; 完成后 GET /threads/$TID 看 values.messages
```
