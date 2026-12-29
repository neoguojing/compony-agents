# app 服务接口（FastAPI + AG-UI）

来源：`src/compony_agents/api.py`、`src/compony_agents/agui.py`。基础地址：本机 `http://localhost:${APP_PORT:-8000}`；Compose 网络内 `http://app:8000`。

> 本服务的机器可读契约由代码自动生成：[`openapi.json`](./openapi.json) 与 [`fastapi.md`](./fastapi.md)（`make api-docs` 重新生成）。以下为生成物不覆盖的运行时语义。

## 端点总览

| 方法 | 路径 | 认证 | 说明 |
| --- | --- | --- | --- |
| POST | `/agent` | 可选 Bearer | AG-UI 主 Agent 运行端点，SSE 事件流 |
| POST | `/files` | 可选 Bearer | 文件上传：保存到业务文件目录并返回可供 Agent 使用的绝对路径 |
| POST | `/api/webhooks/agent-run` | 可选 Bearer | 协议服务器任务完成回调：触发主 Agent graph `ainvoke` |
| GET | `/agent/health` | 无 | AG-UI 适配器自带健康探测 |
| GET | `/healthz` | 无 | 存活检查；不触发模型调用、不探测数据库 |
| GET | `/agents` | 无 | 业务 / 同步 subagent / skills / async_subagents 发现结果 |
| GET | `/docs` / `/openapi.json` | 无 | FastAPI 运行时 Swagger UI / schema |

> 旧 `/modules`、manifest、领域偏好（domain）机制已移除；业务声明由 `subagents/registry.py` 中注册的 `Business` 实例提供。

## 认证与 CORS

- `AGUI_API_KEY` 非空时，`/agent` 与 `/files` 路径要求 `Authorization: Bearer <AGUI_API_KEY>`（恒定时间比较）；`/agent` 失败返回 `401 {"detail": "Invalid AG-UI bearer token"}`，`/files` 失败返回 `401 {"detail": "Invalid bearer token"}`。`OPTIONS` 预检放行。未配置则这两个端点无认证——部署环境必须设置。
- `PROTOCOL_API_KEY` 非空时，`/api/webhooks/agent-run` 要求 `Authorization: Bearer <PROTOCOL_API_KEY>`；协议服务器回调时自动携带同一 key。未配置则回调端点无认证——共享部署环境必须设置。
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
- 若 `AsyncSubAgent.webhook` 已配置（`ResumeAsyncBusiness` 通过 `RESUME_WEBHOOK_URL` / `AGENT_WEBHOOK_URL` 解析），协议服务器在 run 完成/失败/取消后 POST 到 `/api/webhooks/agent-run`，由本服务将结果作为新消息交给主 Agent graph。

curl smoke test（完整场景见 [PDF 测试指南](../testing-pdf.md)）：

```bash
curl -N http://localhost:8000/agent \
  -H 'Accept: text/event-stream' -H 'Content-Type: application/json' \
  --data '{"threadId":"t1","runId":"r1","messages":[{"id":"m1","role":"user","content":"你好"}],"tools":[],"context":[]}'
```

## POST /files — 文件上传

将上传文件保存到指定业务的共享文件目录（resume 对应 `RESUME_FILE_DIR`，默认 `./data/resumes`），
返回服务端绝对路径，可直接作为 `/agent` 消息中的文件路径或提交给业务协议服务器后台解析。
端点只负责存储，不解析或校验 PDF 内容（解析阶段由业务 workflow 校验）。

请求：`multipart/form-data`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `file` | binary | 是 | 上传文件；必须非空，且不超过 20 MiB（`MAX_UPLOAD_BYTES`） |
| `business` | string | 否 | 接收文件的业务 id，默认 `resume`；必须是已注册业务（resume 使用 `RESUME_FILE_DIR`） |

响应 `200`：`FileUploadResponse`

```json
{
  "business": "resume",
  "file_name": "cv.pdf",
  "stored_file_name": "cv-3f2a9c1b8d4e.pdf",
  "file_path": "/var/lib/compony-agents/resumes/cv-3f2a9c1b8d4e.pdf",
  "size_bytes": 245760,
  "content_type": "application/pdf"
}
```

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `business` | string | 业务 id |
| `file_name` | string | 清洗后的原始文件名（去除目录部分，非法字符替换为 `_`） |
| `stored_file_name` | string | 落盘文件名：`<stem>-<12位随机hex><ext>`，避免重名覆盖 |
| `file_path` | string | 服务端绝对路径；app 与业务协议服务器共享同一挂载目录时可直接传给 Agent/协议服务器 |
| `size_bytes` | integer | 写入字节数 |
| `content_type` | string \| null | 客户端声明的 Content-Type |

行为与错误：

- 文件以流式写入目标目录下的临时文件，成功后原子替换为最终文件名；失败/超限时清理临时文件。
- 目标目录由配置 `RESUME_FILE_DIR` 决定（默认 `./data/resumes`，见[配置说明](../configuration.md)），不存在时自动创建。
- `400`：文件为空或文件名非法；`401`：配置了 `AGUI_API_KEY` 但 Bearer token 无效/缺失；
  `404`：未知业务 id；`413`：超过 20 MiB；`422`：缺少 `file` 字段；
  `500`：写入失败；`503`：目标目录不可用（如路径被文件占用或无写权限）。
- Compose 中上传要求 `app` 对共享目录有写权限（挂载不能是 `:ro`），`resume-agent-server`
  仍需读取同一目录。

curl 示例：

```bash
# 可选鉴权：启用 AGUI_API_KEY 时追加 -H "Authorization: Bearer $AGUI_API_KEY"
curl -fsS -X POST http://localhost:8000/files \
  -F "file=@data/resumes/cv.pdf" \
  -F "business=resume"
# → 返回 file_path，例如容器内 /var/lib/compony-agents/resumes/cv-3f2a9c1b8d4e.pdf

# 将返回的 file_path 交给主 Agent，由后台任务解析简历
curl -N http://localhost:8000/agent \
  -H 'Accept: text/event-stream' -H 'Content-Type: application/json' \
  --data '{"threadId":"t-upload","runId":"r-upload","messages":[{"id":"m1","role":"user","content":"用后台异步任务解析 /var/lib/compony-agents/resumes/cv-3f2a9c1b8d4e.pdf"}],"tools":[],"context":[]}'
```

详见自动生成的字段定义 [`fastapi.md`](./fastapi.md) / [`openapi.json`](./openapi.json)。

## POST /api/webhooks/agent-run — 异步任务完成回调

业务协议服务器（如 `resume-agent-server`）在后台 run 进入终态（`success` / `error` /
`cancelled`）后，向 Supervisor 注册的 webhook 地址 POST 本接口。该地址来自
`BusinessRegistry` 解析的 `AsyncSubAgent.webhook`（`ResumeAsyncBusiness` 的 `webhook=""`
占位由 `RESUME_WEBHOOK_URL > AGENT_WEBHOOK_URL` 填充），并在创建 run 时随请求体
`{"webhook": "..."}` 发给协议服务器。

请求 `Content-Type: application/json`：

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `event` | string | 否 | 事件名，协议服务器当前发送 `agent.run.finished` |
| `run_id` | string | 否 | 后台 run id |
| `thread_id` | string | 是 | 协议服务器的子任务 thread id |
| `assistant_id` | string | 否 | 执行的 `graph_id`，如 `resume.pdf_parse` |
| `status` | string | 否 | 终态：`success` / `error` / `cancelled`，默认 `success` |
| `result` | any | 否 | 成功时的 handler 返回结果（JSON 对象/字符串等） |
| `error` | string | 否 | 失败时的错误信息 |
| `parent_thread_id` | string | 否 | 发起该异步任务的主 Agent 会话 thread id（deepagents `config.configurable.deepagents_parent.thread_id`）；存在时主 graph 在该会话上继续 |

请求示例：

```json
{
  "event": "agent.run.finished",
  "run_id": "9f2f1a7c-...",
  "thread_id": "6a8b...-subtask-thread",
  "assistant_id": "resume.pdf_parse",
  "status": "success",
  "result": {"status": "saved", "document_id": "doc-1", "ocr_used": false},
  "error": null,
  "parent_thread_id": "main-thread-1"
}
```

处理逻辑：

1. 目标会话 thread id 取 `parent_thread_id`，缺失时回退 `thread_id`；
2. 将回调内容格式化为用户消息（包含 `assistant_id`、`run_id`、`status`、`result`/`error`）；
3. 调用共享主 Agent graph（与 `/agent` 同一个编译图）的 `ainvoke(...)`：
   ```python
   await graph.ainvoke(
       {"messages": [HumanMessage(content=callback_message)]},
       config={
           "configurable": {"thread_id": target_thread_id},
           "recursion_limit": settings.agent_recursion_limit,
       },
   )
   ```
   主 Agent 基于该消息继续处理并更新同一 thread 的 checkpoint；
4. 返回 `AgentRunWebhookResponse`：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `status` | string | 固定 `processed` |
| `thread_id` | string | 实际写入主 graph 的 thread id |
| `run_id` | string \| null | 透传的回调 run id |
| `assistant_id` | string \| null | 透传的 assistant_id |
| `reply` | string \| null | 主 graph 本轮最后一条消息文本 |

错误码：`401` 配置了 `PROTOCOL_API_KEY` 但 Bearer 无效/缺失；`422` 请求体缺字段（如
`thread_id`）；`502` 主 graph `ainvoke` 抛错（detail 含 `Main agent invocation failed`）。
回调失败不影响协议服务器侧已落库的 run 终态，协议服务器仅记录警告日志。

curl 示例：

```bash
curl -fsS -X POST http://localhost:8000/api/webhooks/agent-run \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $PROTOCOL_API_KEY" \
  --data '{
    "event": "agent.run.finished",
    "run_id": "run-1",
    "thread_id": "sub-thread-1",
    "assistant_id": "resume.pdf_parse",
    "status": "success",
    "result": {"status": "saved", "document_id": "doc-1"},
    "parent_thread_id": "main-thread-1"
  }'
```

配置说明（本机默认 / Compose）：

- 本机 Supervisor：`AGENT_WEBHOOK_URL=http://localhost:8000/api/webhooks/agent-run`（或
  按业务覆盖 `RESUME_WEBHOOK_URL`）。
- Compose `app` 服务：`RESUME_WEBHOOK_URL=http://app:8000/api/webhooks/agent-run`；
  协议服务器需与 `app` 在同一网络（默认 `default` 网络即可）且不拦截回调，见
  `compose.yaml` 中 `app` 环境变量示例。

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
