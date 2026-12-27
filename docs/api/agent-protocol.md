# agent-server 服务接口（Agent Protocol）

来源：`src/compony_agents/protocol_server/`。每实例通过 `PROTOCOL_BUSINESSES` 选择一个或多个异步业务（逗号分隔，或 `*` 选择全部异步业务），托管这些业务的 AsyncSubAgent 后台执行；显式选择同步业务会报错。基础地址：本机 `http://localhost:${PROTOCOL_SERVER_PORT:-2024}`；Compose `http://agent-server:2024`。

## 端点（LangGraph SDK / AsyncSubAgentMiddleware 契约）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/ok` | 存活检查（无需鉴权） |
| POST | `/threads` | 创建 thread（`start_async_task` 前置步骤） |
| POST | `/threads/{thread_id}/runs` | 启动 run；body 含 `assistant_id`、`input.messages`、可选 `multitask_strategy:"interrupt"` |
| GET | `/threads/{thread_id}/runs/{run_id}` | 轮询 run 状态 `pending→running→success/error/cancelled` |
| GET | `/threads/{thread_id}` | 取 thread；成功后 SDK 读 `values.messages` 末条作为结果 |
| POST | `/threads/{thread_id}/runs/{run_id}/cancel` | 取消（真实取消：cancel asyncio task + 状态落库） |

鉴权：`PROTOCOL_API_KEY` 非空时除 `/ok` 外均需 `Authorization: Bearer <key>`；Supervisor 侧由 `business.async_subagents()` 自动带 headers。

## assistant_id → 业务 graph

请求体 `assistant_id` 必须命中本业务 `business.task_handlers()` 注册的 workflow id（当前 resume：`resume.pdf_parse` / `resume.batch_parse`）。未知 assistant 返回 404，detail 列出已注册 id。

输入映射（`extract_user_payload`）：最后一条 user 消息若是 JSON 对象 → 直接作为 graph payload；纯文本 → `{"file_path": <text>}`。路径必须位于 `RESUME_FILE_DIR` 内（PDF workflow 自身校验）。

## 持久化

PostgreSQL `agent_platform`（`DATABASE_URL`）中的 `protocol_threads`（messages/values JSONB）与 `protocol_runs`（status/error/assistant_id）。服务启动自动建表。

## 手工验证

```bash
TID=$(curl -fsS -X POST http://localhost:2024/threads | python3 -c "import json,sys;print(json.load(sys.stdin)['thread_id'])")
curl -fsS -X POST http://localhost:2024/threads/$TID/runs -H 'Content-Type: application/json' \
  -d '{"assistant_id":"resume.pdf_parse","input":{"messages":[{"role":"user","content":"/var/lib/compony-agents/resumes/cv.pdf"}]}}'
# 轮询: GET /threads/$TID/runs/<run_id> ; 完成后 GET /threads/$TID 看 values.messages
```
