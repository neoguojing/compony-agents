# resume 业务 Protocol Server（`resume.pdf_parse`）部署与测试

目标：让 `resume` 的简历 PDF 解析以后台长任务运行——每个 `AsyncSubAgent` 对应一个独立的
协议服务器进程，与 `app` 共用运行时镜像。当前 resume 的异步 subagent 为
`resume-async-pdf-parse`，协议服务器托管的唯一 `graph_id` 为 `resume.pdf_parse`。

## 0. 业务声明（`subagents/resume/business.py`）

业务类只声明原生 `AsyncSubAgent` 数组，不创建协议服务或运行期 handler：

```python
from deepagents import AsyncSubAgent
from compony_agents.subagents.business import Business


class ResumeAsyncBusiness(Business):
    name = "resume"
    description = "Resume intake, parsing, search, and candidate management."
    async_subagents = (
        AsyncSubAgent(
            name="resume-async-pdf-parse",
            description="Parse one resume PDF in the background and store the candidate.",
            graph_id="resume.pdf_parse",
        ),
    )


# registry.py 默认注册的别名（ResumeSyncBusiness 是未登记的同步示例）
ResumeBusiness = ResumeAsyncBusiness
```

协议传输字段（URL/headers）由 `BusinessRegistry.aggregate_async_subagents()` 在装配
Supervisor 时注入，业务类无需知道协议服务器地址。

## 1. 协议服务器定义（`protocol_server/servers/resume_pdf_parse.py`）

`protocol_server/servers/` 为每个 `graph_id` 声明独立服务器处理器；`protocol_server/server.py`
只负责通用 Agent Protocol 端点和生命周期，不含业务逻辑：

```python
class ResumePdfParseServer:
    graph_id = "resume.pdf_parse"

    def create_handler(self, model, checkpointer, settings):
        allowed_file_root = settings.business("resume").get_path("file_dir")
        graph = create_resume_parser_graph(
            model=model,
            checkpointer=checkpointer,
            allowed_file_root=allowed_file_root,
        )

        async def run(payload: dict, task_id: str):
            file_path = payload.get("file_path")
            if not isinstance(file_path, str) or not file_path:
                raise ValueError("resume.pdf_parse payload requires a file_path.")
            return await graph.ainvoke(
                {"file_path": file_path},
                config={"configurable": {"thread_id": task_id}},
            )

        return run
```

`create_handler` 接收平台注入的 `model`、`checkpointer` 与 `Settings`（读取 `RESUME_FILE_DIR`
作为允许读取的 PDF 根目录），不自行读取全局配置。

在 `protocol_server/servers/__init__.py` 的 `SERVERS` 中登记：
`_register(ResumePdfParseServer)`。`SERVERS` 以 `graph_id` 为键，启动时
`get_server(graph_id)` 解析对应的 `SubagentServer`；未登记的 `graph_id` 启动即报错。

handler 签名：`async (payload: dict, thread_id: str) -> Any`。payload 来自请求的最后一条
user 消息：JSON 对象直接透传；纯文本按 `{"file_path": text}` 解释，见
`protocol_server/server.py:extract_user_payload`。

## 2. 启动协议服务器进程（`resume.pdf_parse`）

```bash
DATABASE_URL=postgresql://admin:123456@localhost:5432/agent_platform \
RESUME_FILE_DIR=/path/to/resumes \
RESUME_MCP_URL=http://localhost:4000/resume_mcp/mcp \
python -m compony_agents.protocol_server resume.pdf_parse

# 或通过环境变量 / Makefile
PROTOCOL_GRAPH_ID=resume.pdf_parse python -m compony_agents.protocol_server
make run-protocol-server                    # GRAPH_ID 默认 resume.pdf_parse
```

启动时自动：连接 PostgreSQL → 建 `protocol_threads`/`protocol_runs` 表 → 通过
`protocol_server.servers.get_server("resume.pdf_parse")` 构建 handler → 监听
`PROTOCOL_SERVER_PORT`（默认 `2024`）。一个进程只服务一个 `graph_id`：请求体的
`assistant_id` 必须精确等于 `resume.pdf_parse`，否则返回 404。

## 3. Compose 服务块（当前 `agent-server`）

```yaml
  agent-server:
    image: compony-agents:local
    restart: unless-stopped
    build:
      context: .
      dockerfile: docker/app/Dockerfile
    command: ["python", "-m", "compony_agents.protocol_server"]
    environment:
      OPENAI_MODEL: ${OPENAI_MODEL:-qwen-27b}
      MODEL_DISABLE_THINKING: ${MODEL_DISABLE_THINKING:-true}
      OPENAI_BASE_URL: ${LITELLM_BASE_URL:-http://litellm:4000/v1}
      LITELLM_MASTER_KEY: ${LITELLM_MASTER_KEY:-local-dev-master-key-change-this}
      DATABASE_URL: postgresql://${POSTGRES_USER:-admin}:${POSTGRES_PASSWORD:-123456}@postgres:5432/agent_platform
      RESUME_MCP_URL: http://litellm:4000/resume_mcp/mcp
      RESUME_FILE_DIR: /var/lib/compony-agents/resumes
      PROTOCOL_GRAPH_ID: resume.pdf_parse
      PROTOCOL_SERVER_HOST: 0.0.0.0
      PROTOCOL_SERVER_PORT: "2024"
      PROTOCOL_API_KEY: ${PROTOCOL_API_KEY:-}
    ports:
      - "${PROTOCOL_PORT:-2024}:2024"
    volumes:
      - ${RESUME_HOST_FILE_DIR:-./data/resumes}:/var/lib/compony-agents/resumes:ro
    depends_on:
      resume-mcp:
        condition: service_healthy
      litellm:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:2024/ok')"]
      interval: 30s
      timeout: 5s
      retries: 3
    networks:
      - default
      - resume-private
```

后续新增 async subagent 时，复制该服务块，修改服务名、`PROTOCOL_GRAPH_ID` 与宿主机端口即可。

## 4. Supervisor 侧指向

`BusinessRegistry` 装配置 Supervisor 时按 `<BIZ>_PROTOCOL_URL > AGENT_PROTOCOL_URL` 解析
resume 的协议地址（默认 `http://localhost:2024`；Compose 内为 `http://agent-server:2024`）：

```python
# settings.business_protocol_url("resume")
# RESUME_PROTOCOL_URL 优先，其次 AGENT_PROTOCOL_URL
```

配置 `PROTOCOL_API_KEY` 时，`BusinessRegistry` 自动注入
`Authorization: Bearer <key>` header。

## 5. 测试与验收

### 5.1 自动化测试

```bash
uv run pytest tests/test_protocol_server.py tests/test_business.py \
  tests/test_subagents_registry.py -v
```

覆盖协议端点生命周期/取消/鉴权/未知 assistant、resume handler 构图与 payload 校验、
Business 声明与 Registry 协议传输解析。

### 5.2 resume 业务测试脚本

准备一份简历 PDF（容器内路径必须位于 `RESUME_FILE_DIR`，默认挂载目录
`/var/lib/compony-agents/resumes`；本机模式改成本机 `RESUME_FILE_DIR` 下的绝对路径）：

```bash
mkdir -p data/resumes
cp /path/to/resume.pdf data/resumes/cv.pdf
# Compose 容器内路径：/var/lib/compony-agents/resumes/cv.pdf
```

使用仓库自带脚本完成 `/ok → 创建 thread → 提交 run → 轮询终态 → 读取结果`：

```bash
#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:2024}"
GRAPH_ID="resume.pdf_parse"
PDF_PATH="${PDF_PATH:-/var/lib/compony-agents/resumes/cv.pdf}"

# ① 健康检查
curl -fsS "${BASE_URL}/ok"

# ② 提交 resume.pdf_parse 后台任务并等待结果
#    启用 PROTOCOL_API_KEY 时设置环境变量 PROTOCOL_API_KEY，脚本会自动携带 Bearer header
uv run python scripts/smoke_protocol_server.py \
  --url "$BASE_URL" \
  --graph-id "$GRAPH_ID" \
  --content "$PDF_PATH"

# ③ 核对 run 状态已落库
docker compose exec -T postgres psql -U admin -d agent_platform \
  -c "select run_id, assistant_id, status, left(coalesce(error,''),80) as error
      from protocol_runs
      where assistant_id = 'resume.pdf_parse'
      order by created_at desc limit 5;"

# ④ 若校验通过，核对简历已通过 MCP 落库
docker compose exec -T postgres psql -U admin -d resumes \
  -c "select id, full_name, email, created_at
      from resumes order by created_at desc limit 5;"
```

脚本会打印 run 状态变化与最终 `values.messages` 末条结果（PDF 解析图的 JSON 输出含
`status`、`document_id`、`ocr_used` 等字段）；run 为 `error/cancelled` 或超时返回非 0 退出码。
`--timeout` 可调等待时间（默认 180 秒），`--interval` 调轮询间隔。

### 5.3 等价手工 curl 调用

```bash
# ① 健康
curl -fsS http://localhost:2024/ok                      # {"ok": true}

# ② 建 thread → 提交 run（assistant_id = resume.pdf_parse）
TID=$(curl -fsS -X POST http://localhost:2024/threads \
  | python3 -c "import json,sys;print(json.load(sys.stdin)['thread_id'])")
RUN=$(curl -s -X POST "http://localhost:2024/threads/$TID/runs" \
  -H 'Content-Type: application/json' \
  -d '{"assistant_id":"resume.pdf_parse","input":{"messages":[{"role":"user","content":"/var/lib/compony-agents/resumes/cv.pdf"}]}}' \
  | python3 -c "import json,sys;print(json.load(sys.stdin)['run_id'])")

# ③ 轮询状态 → success 后读结果
curl -fsS "http://localhost:2024/threads/$TID/runs/$RUN" | python3 -m json.tool
curl -fsS "http://localhost:2024/threads/$TID" | python3 -m json.tool

# ④ 取消（仅 pending/running 有效；真取消 asyncio task 并落库）
curl -fsS -X POST "http://localhost:2024/threads/$TID/runs/$RUN/cancel"
```

也可直接发送 JSON payload（例如 `{"file_path": "..."}`），协议服务器会原样交给 handler；
纯文本消息则会自动映射为 `{"file_path": text}`。

## 6. Supervisor 侧验证（模型参与，行为随机）

`/agent` 发"用后台异步任务解析 `/var/lib/compony-agents/resumes/cv.pdf`" → SSE 应出现
`start_async_task` 工具事件与 task id；追问"查一下任务状态"→ `check_async_task`。弱模型可能
不调用或幻觉参数；工具错误经 `ToolException` 回注给模型而非炸 run。

## 7. 契约与语义（排错时先看这里）

| 项 | 行为 |
| --- | --- |
| 托管 graph_id | `resume.pdf_parse`（本实例唯一 `assistant_id`） |
| 输入 | 纯文本 → `{"file_path": text}`；JSON 对象直接透传；`file_path` 必须位于 `RESUME_FILE_DIR` 内且为合法 PDF |
| run 生命周期 | `pending → running → success/error/cancelled`，全部落 `agent_platform.protocol_runs` |
| 结果读取 | SDK 取 `GET /threads/{id}` 的 `values.messages` 末条 assistant 消息（JSON 序列化 handler 返回值） |
| `multitask_strategy:"interrupt"` | 取消同 thread 活跃 run（真取消）后提交新 run；新 run 成功时覆盖 `values` |
| 未知 assistant_id | 404；本实例只托管 `resume.pdf_parse` |
| 执行语义 | at-most-once per run：进程重启不自动重放；调用方用 `check_async_task` 判 status 决定是否重试（副作用需幂等） |
| 端点契约 | 见 [agent-protocol.md](./api/agent-protocol.md) |
