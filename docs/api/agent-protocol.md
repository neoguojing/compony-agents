# agent-server 服务接口（Agent Protocol）

来源：`src/compony_agents/protocol_server/`。每个 async subagent 拥有独立服务器定义（`protocol_server/servers/`，按 `graph_id` 登记）与独立进程；实例启动时通过 CLI 参数或 `PROTOCOL_GRAPH_ID` 指定唯一 `graph_id`，只服务该 graph 的后台执行。基础地址：本机 `http://localhost:${PROTOCOL_SERVER_PORT:-2024}`；Compose `http://agent-server:2024`（每个 async subagent 一个服务块/端口）。

## 端点（LangGraph SDK / AsyncSubAgentMiddleware 契约）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/ok` | 存活检查（无需鉴权） |
| POST | `/threads` | 创建 thread（`start_async_task` 前置步骤） |
| POST | `/threads/{thread_id}/runs` | 启动 run；body 含 `assistant_id`、`input.messages`、可选 `multitask_strategy:"interrupt"` |
| GET | `/threads/{thread_id}/runs/{run_id}` | 轮询 run 状态 `pending→running→success/error/cancelled` |
| GET | `/threads/{thread_id}` | 取 thread；成功后 SDK 读 `values.messages` 末条作为结果 |
| POST | `/threads/{thread_id}/runs/{run_id}/cancel` | 取消（真实取消：cancel asyncio task + 状态落库） |

鉴权：`PROTOCOL_API_KEY` 非空时除 `/ok` 外均需 `Authorization: Bearer <key>`；Supervisor 侧由 `BusinessRegistry` 装配 `AsyncSubAgent` 时自动注入 `Authorization` header。

## assistant_id → 本实例 graph

每个进程只托管一个 `graph_id`（当前 resume：`resume.pdf_parse`）。请求体 `assistant_id` 必须精确等于该实例的 `graph_id`，否则返回 404（detail 指出本实例托管的 assistant_id）。

输入映射（`extract_user_payload`）：最后一条 user 消息若是 JSON 对象 → 直接作为 graph payload；纯文本 → `{"file_path": <text>}`。路径必须位于 `RESUME_FILE_DIR` 内（PDF workflow 自身校验）。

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
