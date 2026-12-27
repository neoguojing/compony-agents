# 新增业务：Protocol Server（异步 Subagent）部署流程

目标：让新业务的后台长任务以 deepagents 原生 `AsyncSubAgent` 形态运行——**每业务一个协议服务器实例**，与 app 共用镜像。以现有 `resume` 为参照，假设新业务 `talent`。

## 0. 前置：业务声明完成

按 [subagent-registration.md](./subagent-registration.md) 已有：

```python
# subagents/talent/business.py
class TalentBusiness(Business):
    name = "talent"
    description = "Talent pool search and management."
    subagents = (
        SubagentSpec(
            name="talent_screener",
            mode="workflow",
            background=True,  # 异步-only；同一业务不能另注册同步入口
            graph_id="talent.screen",
            async_name="talent-async-screen",
            description="Screen one talent profile.",
        ),
    )

    def task_handlers(
        self, model, checkpointer
    ) -> dict[str, TaskHandler]: ...  # graph_id → async handler
```

`task_handlers` 的 handler 签名：`async (payload: dict, thread_id: str) -> Any`（payload 来自请求的最后一条 user 消息，JSON 对象直接透传，纯文本按 `{"file_path": text}` 解释——见 `protocol_server/server.py:extract_user_payload`，新业务可自定义映射）。

## 1. 协议服务器进程（零代码）

服务器是通用的，按业务参数化启动：

```bash
PROTOCOL_BUSINESSES=talent \
DATABASE_URL=postgresql://admin:123456@localhost:5432/agent_platform \
python -m compony_agents.protocol_server        # make run-protocol-server
```

启动时自动：连接 PostgreSQL → 建 `protocol_threads`/`protocol_runs` 表 → 加载异步业务的 `task_handlers()` → 监听 `PROTOCOL_SERVER_PORT`（默认 2024）。`PROTOCOL_BUSINESSES` 未注册、包含未知业务或显式选择同步业务会启动即报错；使用逗号分隔可让一个实例托管多个异步业务，`*` 选择全部异步业务。

## 2. Compose 服务块（复制 agent-server 改两处）

```yaml
  talent-agent-server:                        # ① 服务名
    image: compony-agents:local
    build: {context: ., dockerfile: docker/app/Dockerfile,
            args: {PYTHON_BASE_IMAGE: ${PYTHON_BASE_IMAGE:-public.ecr.aws/docker/library/python:3.12-slim}}}
    command: ["python", "-m", "compony_agents.protocol_server"]
    environment:
      OPENAI_MODEL: ${OPENAI_MODEL:-qwen-27b}
      MODEL_DISABLE_THINKING: ${MODEL_DISABLE_THINKING:-true}
      OPENAI_BASE_URL: ${LITELLM_BASE_URL:-http://litellm:4000/v1}
      LITELLM_MASTER_KEY: ${LITELLM_MASTER_KEY:-local-dev-master-key-change-this}
      DATABASE_URL: postgresql://${POSTGRES_USER:-admin}:${POSTGRES_PASSWORD:-123456}@postgres:5432/agent_platform
      PROTOCOL_BUSINESSES: talent             # ② 异步业务 id，可逗号分隔或 *
      PROTOCOL_SERVER_HOST: 0.0.0.0
      PROTOCOL_SERVER_PORT: "2024"            # 容器内固定 2024，宿主机映射换端口
      # 业务自有资源（如 TALENT_MCP_URL / TALENT_FILE_DIR）按需添加
    ports:
      - "${TALENT_PROTOCOL_PORT:-2025}:2024"
    depends_on:
      litellm: {condition: service_healthy}
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:2024/ok')"]
      interval: 30s
      timeout: 5s
      retries: 3
    networks: [default, resume-private]
```

## 3. Supervisor 侧指向

多业务多实例时，Supervisor 按 `<BIZ>_PROTOCOL_URL > PROTOCOL_SHARED_URL > AGENT_PROTOCOL_URL`
解析异步 carrier；业务声明无需为每个实例写硬编码地址：

```python
# subagents/talent/business.py
# backends.py 自动调用 settings.business_protocol_url("talent")
# app 环境可设置 TALENT_PROTOCOL_URL=http://talent-agent-server:2024
```

app 容器 env 同步注入该变量。配置 `PROTOCOL_API_KEY` 时 headers 自动携带。

## 4. 端到端验证（不经 Supervisor 的确定性路径）

```bash
# ① 健康
curl -fsS http://localhost:2025/ok                      # {"ok": true}

# ② 建 thread → 提交 run（assistant_id = graph_id）
TID=$(curl -fsS -X POST http://localhost:2025/threads | python3 -c "import json,sys;print(json.load(sys.stdin)['thread_id'])")
curl -s -X POST http://localhost:2025/threads/$TID/runs -H 'Content-Type: application/json' \
  -d '{"assistant_id":"talent.screen","input":{"messages":[{"role":"user","content":"{\"talent_id\":\"t-1\"}"}]}}'

# ③ 轮询状态 → success 后读结果
curl -fsS http://localhost:2025/threads/$TID | python3 -m json.tool   # values.messages 末条 = 结果
# ④ 取消（真取消：asyncio task + 状态落库）
curl -fsS -X POST http://localhost:2025/threads/$TID/runs/$RUN/cancel
```

库内核对：

```sql
select run_id, assistant_id, status, error from protocol_runs order by created_at desc limit 5;
```

## 5. Supervisor 侧验证（模型参与，行为随机）

`/agent` 发"用后台任务做 XX"→ SSE 应出现 `start_async_task` 工具事件与 task id；追问"查一下任务状态"→ `check_async_task`。弱模型可能不调用或幻觉参数；工具错误经 `ToolException` 回注给模型而非炸 run。

## 6. 契约与语义（排错时先看这里）

| 项 | 行为 |
| --- | --- |
| run 生命周期 | `pending → running → success/error/cancelled`，全部落 `protocol_runs` |
| 结果读取 | SDK 取 `GET /threads/{id}` 的 `values.messages` 末条 assistant 消息（JSON 序列化的 handler 返回值） |
| `multitask_strategy:"interrupt"` | 取消同 thread 活跃 run（真取消）并清 values 后重跑 |
| 未知 assistant_id | 404，detail 列出本实例已注册 id |
| 执行语义 | at-most-once per run：进程重启不自动重放；调用方用 `check_async_task` 判 status 决定是否重试（副作用需幂等） |
| 端点契约 | 见 [agent-protocol.md](./api/agent-protocol.md) |
