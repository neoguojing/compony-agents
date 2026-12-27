# resume 业务 MCP 服务（独立部署）

来源：`src/compony_agents/subagents/resume/mcp/server.py`（FastMCP，`stateless_http=True`）。独立服务部署：compose `resume-mcp` 服务块（每业务一个），入口 `python -m compony_agents.subagents.resume.mcp.server`。

## 连接方式

| 途径 | Endpoint | 认证 |
| --- | --- | --- |
| **标准路径（经 LiteLLM 代理）** | 本机 `http://localhost:4000/resume_mcp/mcp`；Compose `http://litellm:4000/resume_mcp/mcp` | header `x-litellm-api-key: Bearer <LITELLM_MASTER_KEY>` |
| 直连服务（仅内网调试） | `http://resume-mcp:8002/mcp` | 无——依赖网络隔离（仅 `mcp-private`/`resume-db` 网络可达，不发布宿主机端口） |

- Transport：Streamable HTTP。URL/header 声明均在代码侧：`business.mcp_connection()` 返回 `MCPConfig`（值取 `RESUME_MCP_URL` 等类型化 settings）；客户端统一由 `langchain.mcp.MCPAdapter` 发现并调用 MCP 工具；PDF workflow 的 `MCPResumeRepository` 同样经 `MCPAdapter` 访问。
- 独立运行（调试）：`python -m compony_agents.subagents.resume.mcp.server`，监听 `RESUME_MCP_HOST`/`RESUME_MCP_PORT`。

## 工具清单

返回值均为 JSON（Pydantic `model_dump(mode="json")`）。

| 工具 | 参数 | 返回 | 说明 |
| --- | --- | --- | --- |
| `create_resume` | `resume: ResumeCreate` | `ResumeRecord` | 创建候选人简历 |
| `get_resume` | `resume_id: str` | `ResumeRecord \| null` | 按 ID 取单条 |
| `search_resumes` | `query: str = ""`, `skills: list[str] \| None`, `limit: int = 50` | `ResumeRecord[]` | 候选人文本 + 必备技能过滤；`limit` 强制 1–100 |
| `update_resume` | `resume_id: str`, `updates: ResumeUpdate` | `ResumeRecord` | 局部更新（只改显式提供的字段） |
| `delete_resume` | `resume_id: str` | `{"id","status":"deleted"}` | 永久删除 |

## Schema（`domains/resume/models.py`）

`ResumeCreate`（`extra="forbid"`，多余字段直接报错）：

| 字段 | 类型 | 约束 |
| --- | --- | --- |
| `full_name` | str | 必填，1–200，去空白非空 |
| `email` | str? | ≤320，正则 `[^@\s]+@[^@\s]+\.[^@\s]+`，空串归一为 null |
| `phone` | str? | ≤80 |
| `location` / `current_title` | str? | ≤200 |
| `summary` | str? | — |
| `years_experience` | float? | 0–80 |
| `skills` | str[] | 默认 `[]` |
| `work_experience[]` | `company`,`title` 必填非空；`start_date`/`end_date`(date?) 且 end ≥ start | |
| `education[]` | `institution` 必填非空；`degree`,`field_of_study`,`graduation_date` 可选 | |
| `source_file_name` | str? | ≤255；仅文件名，不存主机绝对路径 |

`ResumeUpdate`：同字段但全部可选；`full_name` 不允许显式传 null。
`ResumeRecord` = `ResumeCreate` + `id` / `created_at` / `updated_at`。

## 边界

- 简历业务表 `resumes` 只有本服务读写（`PostgresResumeStore`，DSN=`RESUME_DATABASE_URL`）；Agent/worker 一律经 MCP 工具边界访问。
- 领域侧工具暴露受业务类 `ResumeBusiness.mcp_tools` allowlist 控制（当前放行全部五个工具）。
