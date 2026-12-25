# worker 服务接口（后台任务队列）

来源：`src/compony_agents/workers/async_tasks.py`、`src/compony_agents/platform/tasks/`。**worker 无 HTTP/MCP 端点，不发布任何端口**；它与外部世界的全部接口是：Supervisor 的两个工具（经 app 的 `/agent` 间接使用）与 PostgreSQL `agent_tasks` 队列表。

## Supervisor 任务工具

定义于 `platform/tasks/tools.py`，仅当 `DATABASE_URL` 非空时挂载到主 Agent。

### submit_background_task(module_id, workflow_id, payload) → task 受理

- 校验 `workflow_id` 在 `config/modules/<module_id>/module.toml` 的 `background_workflows` 白名单内，否则报错；未注册 handler 的 workflow 在装配期即失败。
- owner = `configurable.user_id`，缺省回退 `thread_id`。
- 立即返回 `{"task_id": "...", "status": "queued"}`，不等待执行。

### get_background_task(task_id) → 任务状态

按 owner 隔离查询（他人任务返回 not found）：

```json
{
  "task_id": "...", "module_id": "resume", "workflow_id": "resume.pdf_parse",
  "status": "queued|running|completed|failed",
  "result": {...}, "error": "...",
  "attempt_count": 1, "max_attempts": 3
}
```

## 已注册 workflow 的 payload 契约

来源：`domains/resume/tasks.py`。

| workflow_id | payload | 语义 |
| --- | --- | --- |
| `resume.pdf_parse` | `{"file_path": "<容器内绝对路径>"}` | 单份 PDF 走完整解析图；路径必须位于 `RESUME_FILE_DIR` 内 |
| `resume.batch_parse` | `{"file_paths": ["<路径>", ...]}` | `Send` fan-out：≤100 项、并发 4，逐项返回成功/失败，单项失败不阻断 |

## 队列语义（对接方需知）

- 领取：`FOR UPDATE SKIP LOCKED` + lease（`ASYNC_TASK_LEASE_SECONDS`，默认 120s）+ heartbeat 续租；执行异常在未达 `ASYNC_TASK_MAX_ATTEMPTS`（默认 3）时重新排队。
- **at-least-once**：副作用完成与状态写回之间进程退出会导致重试，外部副作用应幂等。
- 轮询间隔 `ASYNC_TASK_POLL_SECONDS`（默认 1s）。
- 启动硬性要求 `DATABASE_URL`，为空直接 `RuntimeError`。多副本可 `docker compose up --scale worker=2`。

## 直接查库（运维视角）

```bash
docker compose exec -T postgres psql -U admin -d agent_platform \
  -c "select id, workflow_id, status, attempt_count, left(coalesce(error,''),60)
      from agent_tasks order by created_at desc limit 5;"
```
