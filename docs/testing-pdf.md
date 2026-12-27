# PDF 解析完整功能测试指南(运行服务 + 调用 API)

本文描述如何把系统跑起来,通过 HTTP API 端到端测试 PDF 解析的完整功能:文字简历解析、扫描件 OCR、异步后台任务（Agent Protocol）、持久化落库以及各类失败场景。自动化单元测试请看第 7 节;流程内部结构见[架构文档](./architecture.md)。

被验证的完整链路:

```text
curl → POST /agent (AG-UI SSE)
     → Supervisor(app) → resume_parser / start_async_task → agent-server(协议服务器)
     → PDF Workflow(check → 提取/OCR → LLM 抽取 → 校验 → 保存)
     → LiteLLM(:4000 模型) → resume-mcp(独立业务 MCP 服务) → PostgreSQL(resumes)；run 状态 → agent_platform(protocol_threads/protocol_runs)
```

## 1. 前置条件

- Docker Engine + Compose v2;Python 3.11+ 与 uv(仅本机模式需要)
- 模型可用:默认别名 `qwen-27b` 需要宿主机 Ollama 运行并已拉取 `qwen3.8:27b`,或修改 `.env` / `config/litellm/config.yaml` 指向云端模型
- 一份真实简历 PDF 用于测试(如何生成见第 3 节)

## 2. 启动服务

```bash
cp .env.example .env          # 已有 .env 时跳过
docker compose up --build -d  # app / resume-mcp / agent-server / litellm / postgres
docker compose ps             # 等待所有服务 healthy
```

冒烟检查(确认 API 层活着、resume 模块已启用):

```bash
curl -fsS http://localhost:8000/healthz
curl -fsS http://localhost:8000/agents    | python3 -m json.tool
curl -fsS http://localhost:8000/agents   | python3 -m json.tool   # resume + resume_parser/resume_batch_parser + async_subagents
```

配置了 `AGUI_API_KEY` 时,后续所有 `/agent` 请求都要加 `-H "Authorization: Bearer <AGUI_API_KEY>"`。

> 注意:`resume-mcp`、`agent-server` 与 `app` 使用同一运行时镜像，但由各服务的 Compose `command` 启动不同模块（MCP、Protocol server、API）；这些命令会覆盖 Dockerfile 的默认 API `CMD`。若改过 `docker/app/Dockerfile`(OCR 需要镜像内的 tesseract),先 `docker compose build app` 再 up。

## 3. 准备测试 PDF

### 3.1 放置文件(关键:路径必须是容器内路径)

Compose 把宿主机 `./data/resumes/`(`RESUME_HOST_FILE_DIR`)只读挂载进 app 和 agent-server 的 `/var/lib/compony-agents/resumes/`(`RESUME_FILE_DIR`)。API 消息里的文件路径必须写**容器内路径**,且只能位于该目录内(越界会被 `check_file` 拒绝):

```bash
mkdir -p data/resumes
cp /path/to/真实简历.pdf data/resumes/cv.pdf
# 容器内路径即 /var/lib/compony-agents/resumes/cv.pdf
```

系统当前没有 HTTP 上传接口,放文件进目录就是部署者的"上传"方式。

### 3.2 生成各类夹具(可选)

```python
# gen_fixtures.py — 在仓库根目录运行: python3 -I gen_fixtures.py
import pymupdf

TEXT = "张三,8 年后端经验,精通 Python。曾就职于某某科技,负责支付网关。2015-2019 北京大学 计算机学士。联系:zhangsan@example.com,+86-138-0000-0000"

# ① 文字版简历(直走 pypdf 提取)
with pymupdf.open() as doc:
    page = doc.new_page()
    for i in range(0, len(TEXT), 40):
        page.insert_text((72, 72 + (i // 40) * 18), TEXT[i : i + 40])
    doc.save("data/resumes/cv.pdf")

# ② 扫描版(无文字层,触发 OCR 回退)
with pymupdf.open() as doc:
    page = doc.new_page()
    page.insert_image(page.rect, filename="resume_photo.png")  # 任意简历截图
    doc.save("data/resumes/scan.pdf")

# ③ 加密版(应被拒绝)
with pymupdf.open() as doc:
    doc.new_page().insert_text((72, 72), "secret")
    doc.save(
        "data/resumes/encrypted.pdf",
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw="o",
        user_pw="u",
    )

# ④ 坏文件(应被拒绝)
open("data/resumes/fake.pdf", "wb").write(b"not a pdf at all")
```

中文扫描件 OCR 需把 `create_resume_parser_*` 的 `ocr_language` 配成 `chi_sim`(默认 `eng`);镜像里已安装 `tesseract-ocr-chi-sim` 语言包。

## 4. 调用 API:同步解析(核心用例)

向 `POST /agent` 发送 AG-UI `RunAgentInput`,通过 SSE 流观察执行过程。用固定 `threadId` 保持会话:

```bash
curl -N -s http://localhost:8000/agent \
  -H 'Accept: text/event-stream' -H 'Content-Type: application/json' \
  --data '{
    "threadId": "pdf-test-1",
    "runId": "pdf-run-1",
    "messages": [
      {"id": "m1", "role": "user",
       "content": "请解析这份简历:/var/lib/compony-agents/resumes/cv.pdf"}
    ],
    "tools": [], "context": []
  }' | tee sse_sync.log
```

**预期观察点**(`tee` 到文件便于回看):

- SSE 事件流中出现向 `resume_parser` 子 Agent 的委派 / `TOOL_CALL` 事件;
- 子 Agent 返回的 JSON 内容含 `"status": "saved"`、非空 `document_id`、`"ocr_used": false`;
- 最终助手回复汇总了解析出的候选人字段(姓名、邮箱、经历等,遵循 `ResumeCreate` schema)。

快速判定:

```bash
grep -o '"status": *"[a-z_]*"' sse_sync.log | sort | uniq -c   # 期望出现 saved
```

## 5. 调用 API:异步后台任务(resume.pdf_parse / resume.batch_parse)

长任务走 deepagents 原生 AsyncSubAgent:Supervisor 用 `start_async_task` 把 run 提交到 resume 业务的 Agent Protocol server(`agent-server`,即 `compony_agents.protocol_server`,assistant_id=workflow id),立即拿到 task id;`check_async_task` 查询。

```bash
curl -N -s http://localhost:8000/agent \
  -H 'Accept: text/event-stream' -H 'Content-Type: application/json' \
  --data '{
    "threadId": "pdf-test-2",
    "runId": "pdf-run-2",
    "messages": [
      {"id": "m1", "role": "user",
       "content": "把 /var/lib/compony-agents/resumes/scan.pdf 用后台异步任务解析,用 OCR"}
    ],
    "tools": [], "context": []
  }' | tee sse_task.log
```

**流程与观察点**:

1. SSE 中出现 `start_async_task` 工具调用,返回 task id(对应协议 run);
2. 用同一 `threadId` 追问:`"查一下刚才任务的状态"` → `check_async_task` 事件,状态 `pending/running → success`,`result` 内 `"ocr_used": true`、`"status": "saved"`;
3. 数据库侧确认 run 真实落库:

   ```bash
   # protocol_runs/protocol_threads 在平台库 agent_platform(业务简历数据才在 resumes)
   docker compose exec -T postgres psql -U admin -d agent_platform \
     -c "select run_id, assistant_id, status, left(coalesce(error,''),60) as err
         from protocol_runs order by created_at desc limit 5;"
   ```

4. 也可直接调协议服务器验证(不经 Supervisor):`POST /threads` → `POST /threads/{id}/runs`(body 带 `assistant_id`)→ 轮询 `GET /threads/{id}/runs/{run_id}`。契约见 [agent-protocol.md](./api/agent-protocol.md)。

批量解析同理:assistant_id 用 `resume.batch_parse`,payload 为 `{"file_paths": [...]}`(或消息内容直接给 JSON);预期逐项返回结果,单项失败不阻断其他项(批次上限 100、并发 4)。

## 6. 验证与失败场景

### 6.1 落库验证

- 对话验证:追问 `"搜索刚入库的候选人,关键词 zhangsan"` → Supervisor 走 `search_resumes` MCP 工具返回记录;
- 直接查库:

  ```bash
  docker compose exec -T postgres psql -U resume -d resumes \
    -c "select id, full_name, email, years_experience, created_at
        from resumes order by created_at desc limit 5;"
  ```

### 6.2 失败/边界用例(逐个替换第 4 节消息中的路径)

| 用例 | 请求路径 | 预期行为 |
| --- | --- | --- |
| 加密 PDF | `.../encrypted.pdf` | 报错 `Encrypted PDF files are not supported`,任务 `failed`,不落库 |
| 越界路径 | `/etc/passwd` 或 `/var/lib/compony-agents/memory/x.pdf` | 报错 `must be under the configured directory` |
| 不存在的文件 | `.../absent.pdf` | 报错 `PDF file does not exist` |
| 坏 PDF | `.../fake.pdf`(无 `%PDF-` 魔数) | 报错 `File is not a valid PDF` |
| 无效字段文本 | 解析一份与简历无关的乱码 PDF | `status=needs_review`;LLM 最多调用 3 次(初次 + 2 次定向重试),`resumes` 表无新记录 |
| 扫描 PDF | `.../scan.pdf` | 同步/异步均自动 OCR,结果 `"ocr_used": true` |
| run 失败排查 | 协议 run 到达 `error` | `protocol_runs.error` 带 `type(error): message`;`docker compose logs agent-server` 看 traceback |

agent-server 侧异常查看:`docker compose logs -f agent-server`(graph 异常写入 `protocol_runs.error`)。

## 7. 不启动全栈的补充测试

### 7.1 单元/集成测试(离线,确定性)

```bash
uv run --extra dev pytest tests/test_pdf_parser.py tests/test_pdf_parser_real.py -v
```

覆盖:图路由、重试上限、OCR 回退、加密拒绝、真实 pypdf 读取、金额/币种与异步业务校验、越界与非 PDF 拒绝、checkpointer 透传。

### 7.2 本机服务模式(改代码调试用)

```bash
# DATABASE_URL 默认已指向 localhost:5432(先按 develop.md §3 起本机 PostgreSQL);
# .env 另设 RESUME_FILE_DIR=<本机绝对路径>/data/resumes、RESUME_MCP_URL 指向可访问的 MCP
make run          # 终端 1:API :8000
make run-protocol-server   # 终端 2:后台任务协议服务器(PROTOCOL_BUSINESSES=resume,测第 5 节需要)
make run-resume-mcp      # 终端 3:resume 业务 MCP 服务(第 4/5 节入库/检索需要)
```

随后用第 4/5 节同样的 curl 打 `http://localhost:8000/agent`,文件路径改用 `RESUME_FILE_DIR` 的本机路径。

## 8. 验收清单

- [ ] `/healthz`、`/agents`、`agent-server:/ok`、resume-mcp 端口存活正常,resume 业务与两个 workflow/async assistant 已注册
- [ ] 文字 PDF 同步解析:`status=saved`,`ocr_used=false`,数据库可查到简历
- [ ] 扫描 PDF:自动 OCR,`ocr_used=true`,落库
- [ ] 异步任务:`start_async_task` 立即返回;run 状态 pending → running → success;`check_async_task` 可查结果;`protocol_runs` 表同步
- [ ] 批量解析:逐项结果,单项失败不阻断
- [ ] 加密 / 越界 / 不存在 / 坏文件:按第 6.2 节预期报错,均不落库
- [ ] 字段无效文本:`needs_review`,模型调用 ≤3 次
- [ ] `make test` / 第 7.1 节用例全绿

## 9. 常见问题

| 现象 | 处理 |
| --- | --- |
| run 一直 `pending` | agent-server 未启动或不健康:`docker compose ps`、`logs agent-server`;确认 `DATABASE_URL` 已配置 |
| OCR 报错 / 结果为空 | 镜像缺 tesseract(旧镜像):`docker compose build app` 重建;中文需 `ocr_language="chi_sim"` |
| `/agent` 返回 401 | 未带 `Authorization: Bearer <AGUI_API_KEY>` |
| 模型无响应 | Ollama 未启动或未拉 `qwen3.8:27b`;`logs litellm` 查上游错误 |
| `file_path` 被拒 | 使用了宿主机路径。容器内路径是 `/var/lib/compony-agents/resumes/...` |
| 重启后任务丢失上下文 | 确认 app/agent-server 都配置了同一 `DATABASE_URL`(内存后端不持久) |
