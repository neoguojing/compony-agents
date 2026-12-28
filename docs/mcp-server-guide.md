# resume 业务 MCP 服务（独立部署与测试）

MCP 在本平台的定位：**业务的数据库/外部系统访问边界**。`resume-mcp` 是独立的 FastMCP
Streamable HTTP 服务，独占简历业务表 `resumes`（`resumes` 库）；API、协议服务器等 Agent
进程不直连该表，只通过 `langchain.mcp.MCPAdapter` 调用本服务暴露的工具。

## 1. 目录与代码：`subagents/resume/mcp/`

```text
src/compony_agents/subagents/resume/mcp/
├── __init__.py
├── server.py     # FastMCP 工具定义 + build_server() 工厂 + __main__ 入口
└── store.py      # PostgresResumeStore：唯一允许直连 resumes 库的代码
```

`server.py` 的关键结构（实际实现见该文件）：

```python
from fastmcp import FastMCP
from compony_agents.settings import get_settings
from compony_agents.subagents.resume.mcp.store import PostgresResumeStore
from compony_agents.subagents.resume.models import ResumeCreate, ResumeUpdate

DEFAULT_DATABASE_URL = "postgresql://admin:123456@localhost:5432/resumes"


def _store() -> PostgresResumeStore:
    config = get_settings().business("resume")
    return PostgresResumeStore(config.get("database_url", DEFAULT_DATABASE_URL))


def create_resume(resume: ResumeCreate) -> dict:
    """Create a candidate resume record from validated parser output."""
    return _store().create(resume).model_dump(mode="json")


# 其余工具：get_resume / search_resumes / update_resume / delete_resume


TOOL_FUNCTIONS = (
    create_resume,
    get_resume,
    search_resumes,
    update_resume,
    delete_resume,
)


def build_server() -> FastMCP:
    server = FastMCP("Resume records")
    for tool in TOOL_FUNCTIONS:
        server.tool()(tool)
    return server


mcp = build_server()


if __name__ == "__main__":
    config = get_settings().business("resume")
    mcp.run(
        transport="streamable-http",
        host=config.get("mcp_host", "0.0.0.0"),
        port=int(config.get("mcp_port", "8002")),
        stateless_http=True,
    )
```

要点：
- **工具函数保持普通可调用**（不加模块级装饰器绑定），由 `build_server()` 注册——每个实例一套干净的 session manager，测试可以反复构建；
- 入参/出参是 Pydantic 模型（`ResumeCreate`/`ResumeUpdate`/`ResumeRecord`，`extra="forbid"`），MCP 层是最后校验防线；
- `store.py` 唯一持有业务库连接（`RESUME_DATABASE_URL`，Compose 注入内部 DSN），建表与索引首次访问自动完成；
- 服务配置全部走 `resume` 业务命名空间：`RESUME_MCP_HOST`（默认 `0.0.0.0`）、`RESUME_MCP_PORT`（默认 `8002`）、`RESUME_DATABASE_URL`。

工具清单：`create_resume` / `get_resume` / `search_resumes` / `update_resume` / `delete_resume`
（参数与返回见 [api/resume-mcp.md](./api/resume-mcp.md)）。

## 2. 独立部署：Compose 服务块

Compose 中的 `resume-mcp` 服务与 `app`、`agent-server` 共用运行时镜像，只是 `command` 不同：

```yaml
  resume-mcp:
    image: compony-agents:local
    restart: unless-stopped
    build:
      context: .
      dockerfile: docker/app/Dockerfile
    command: ["python", "-m", "compony_agents.subagents.resume.mcp.server"]
    environment:
      RESUME_MCP_HOST: 0.0.0.0
      RESUME_MCP_PORT: "8002"
      RESUME_DATABASE_URL: postgresql://${POSTGRES_USER:-admin}:${POSTGRES_PASSWORD:-123456}@postgres:5432/${POSTGRES_DB:-resumes}
    expose:
      - "8002"
    networks:
      - resume-db
      - mcp-private
    depends_on:
      postgres:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "python", "-c", "import socket; socket.create_connection(('localhost', 8002), timeout=2).close()"]
      interval: 30s
      timeout: 5s
      retries: 3
```

网络约束：`resume-mcp` 不发布宿主机端口，只接入 `resume-db`（访问 PostgreSQL）与
`mcp-private`（供 LiteLLM 访问）；外部经 LiteLLM 鉴权层访问。

## 3. LiteLLM 上游（`config/litellm/config.yaml`）

```yaml
mcp_servers:
  resume_mcp:
    url: http://resume-mcp:8002/mcp
    transport: http
```

LiteLLM 暴露 `/resume_mcp/mcp`，鉴权复用 `LITELLM_MASTER_KEY`（header `x-litellm-api-key`）。
改完配置后执行 `docker compose restart litellm`（配置文件是挂载卷，需要重启加载）。

## 4. 业务侧接线（MCP 客户端）

Business 类只声明 subagent，不声明 MCP server 或连接配置（无 `mcp_server` / `mcp_tools` /
`mcp_connection` / `build_mcp_server`）。resume 的客户端在 `subagents/resume/parser.py` 的
`MCPResumeRepository` 中，用 `MCPAdapter` 发现并调用 `create_resume`：

```python
class MCPResumeRepository:
    def __init__(self, server_url: str, *, headers: dict[str, str] | None = None):
        self.server_url = server_url
        self.headers = dict(headers or {})

    def _connection(self) -> dict:
        return {"mcpServers": {"resume": {"url": self.server_url, "headers": self.headers}}}

    async def save(self, document: BaseModel, *, source_path: Path) -> str:
        async with MCPAdapter(self._connection()) as adapter:
            tools = await adapter.list_tools()
            create_resume = next(t for t in tools if t.name == "create_resume")
            # 调用 create_resume 并解析返回的 record id ...
```

连接参数来自 resume 业务配置：

- URL：`settings.business("resume").get("mcp_url", "http://localhost:4000/resume_mcp/mcp")`，即 `RESUME_MCP_URL`；
- 鉴权头：`x-litellm-api-key: Bearer <LITELLM_MASTER_KEY>`；
- Compose 网络内 URL 为 `http://litellm:4000/resume_mcp/mcp`，由 LiteLLM 转发到 `resume-mcp:8002/mcp`。

本地/未来同步 subagent 如需 MCP 工具集，也在自己的运行时包装内部使用 `MCPAdapter`
（见 [protocol-server-guide.md](./protocol-server-guide.md) 与 `business.py` 注释），不把 MCP 连接信息放进 `Business` 契约。

## 5. 消费路径

| 路径 | 用途 | 配置来源 |
| --- | --- | --- |
| PDF workflow 内直连 | 简历解析完成后 `MCPResumeRepository.save()` 调用 `create_resume` 入库 | `RESUME_MCP_URL` → LiteLLM `/resume_mcp/mcp` |
| Agent 工具调用 | 需要 MCP 工具集的业务 subagent 在包装内 `MCPAdapter.list_tools()` 后交给 `create_agent` | `<BIZ>_MCP_URL` + `x-litellm-api-key` |

当前默认注册的 resume 是异步业务（`ResumeAsyncBusiness`），Supervisor 不直接暴露 resume
MCP 搜索/CRUD 工具；解析图在协议服务器进程内通过 `MCPResumeRepository` 调用 MCP。

## 6. 测试与验收

### 6.1 离线单元测试

```bash
uv run pytest tests/test_resume.py -v
```

覆盖模型校验、MCP 工具清单（`create_resume` 等五个工具）、store CRUD 与解析器经
`MCPResumeRepository` 入库/送审；涉及 PostgreSQL 的用例读取 `RESUME_TEST_DATABASE_URL`，
未设置时自动跳过。

### 6.2 启动服务

```bash
docker compose up -d --build postgres resume-mcp litellm
docker compose ps
```

### 6.3 resume 业务测试脚本

仓库自带两个 MCP 冒烟脚本：

- `scripts/smoke_mcp.py`：通用 MCP 连通性检查（列工具，可选调用单个工具）；
- `scripts/smoke_resume_mcp.py`：resume 业务完整 CRUD 冒烟（创建 → 查询 → 搜索 → 更新 → 删除）。

建议直接执行完整测试脚本：

```bash
#!/usr/bin/env bash
set -euo pipefail

export LITELLM_MASTER_KEY="${LITELLM_MASTER_KEY:-local-dev-master-key-change-this}"
MCP_URL="${MCP_URL:-http://localhost:4000/resume_mcp/mcp}"

# ① 连通性与工具清单
uv run python scripts/smoke_mcp.py \
  --url "$MCP_URL" \
  --api-key "$LITELLM_MASTER_KEY"

# ② resume CRUD 生命周期（临时记录，结束后自动删除；--keep 可保留）
uv run python scripts/smoke_resume_mcp.py \
  --url "$MCP_URL" \
  --api-key "$LITELLM_MASTER_KEY"

# ③ 可选：单独调用只读搜索工具
uv run python scripts/smoke_mcp.py \
  --url "$MCP_URL" \
  --api-key "$LITELLM_MASTER_KEY" \
  --tool search_resumes \
  --args '{"query": "", "limit": 5}'
```

`smoke_resume_mcp.py` 验证内容：
1. `list_tools()` 必须暴露 `create_resume` / `get_resume` / `search_resumes` / `update_resume` / `delete_resume`；
2. `create_resume` 创建带唯一 email 的临时候选人并返回 `id`；
3. `get_resume` 按 id 读回同一记录；
4. `search_resumes` 按 email 能搜索到该记录；
5. `update_resume` 修改 `current_title` 生效；
6. `delete_resume` 删除并返回 `{"id","status":"deleted"}`；异常或中断时 `finally` 尽力清理临时记录。

可选数据库核对：

```bash
docker compose exec -T postgres psql -U admin -d resumes \
  -c "select id, full_name, email, current_title, created_at
      from resumes order by created_at desc limit 5;"
```

## 7. 边界清单（评审时对照）

- [ ] `store.py` 是 `resumes` 库唯一读写点，Agent / 协议服务器不直连该表
- [ ] MCP 服务无自证鉴权，靠 LiteLLM key + 内网隔离；不发布宿主机端口
- [ ] `TOOL_FUNCTIONS` 为纯函数，Pydantic 校验在工具入口生效
- [ ] Business 类不声明 MCP server/连接；客户端仅在 subagent/解析器包装内用 `MCPAdapter`
- [ ] 独立部署失败不影响其他业务；`resume-mcp` 与平台数据库服务隔离
