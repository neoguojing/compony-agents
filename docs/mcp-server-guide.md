# 新增业务：构建独立 MCP 服务流程

MCP 在本平台的定位：**业务的数据库/外部系统访问边界**。同步业务的领域 Agent 不直连业务表，只能通过 MCP 工具读写；异步-only 业务由后台执行图通过 MCP 访问。MCP 服务独立进程部署、独立伸缩、独立授权。以新业务 `talent` 为参照（现有 `resume` 实现全程可对照）。

## 1. 目录与代码：`subagents/talent/mcp/`

```text
subagents/talent/mcp/
├── __init__.py
├── server.py     # FastMCP 工具定义 + build_server() 工厂 + __main__ 入口
└── store.py      # 业务 PostgreSQL 读写（唯一允许直连 talent 库的代码）
```

`server.py` 模板（照 `subagents/resume/mcp/server.py` 结构）：

```python
import os
from fastmcp import FastMCP

from compony_agents.settings import get_settings
from compony_agents.subagents.talent.mcp.store import PostgresTalentStore
from compony_agents.subagents.talent.models import TalentCreate, TalentUpdate


def create_talent(talent: TalentCreate) -> dict:
    """Create a talent pool record from validated input."""
    return _store().create(talent).model_dump(mode="json")


def search_talents(query: str = "", skills: list[str] | None = None, limit: int = 50) -> list[dict]:
    """Search talents by text and required skills."""
    ...


TOOL_FUNCTIONS = (create_talent, search_talent)  # 工具=普通函数，便于单测


def build_server() -> FastMCP:
    server = FastMCP("Talent records")
    for tool in TOOL_FUNCTIONS:
        server.tool()(tool)
    return server


mcp = build_server()  # 模块级实例：测试用 + 独立运行


if __name__ == "__main__":
    mcp.run(
        transport="streamable-http",
        host=os.getenv("TALENT_MCP_HOST", "0.0.0.0"),
        port=int(os.getenv("TALENT_MCP_PORT", "8003")),  # 每业务独立端口
        stateless_http=True,  # 免会话管理，横向友好
    )
```

要点：
- **工具函数保持普通可调用**（不加模块级装饰器绑定），由 `build_server()` 注册——每个实例一套干净的 session manager，测试可以反复构建；
- 入参/出参用 Pydantic 模型（`extra="forbid"` + 字段校验），MCP 层就是最后防线；
- `store.py` 独占业务库连接（DSN 走 `TALENT_DATABASE_URL` 环境变量，Compose 注入内部 DSN）。

## 2. 独立部署：Compose 服务块

每业务复制一块（同 app 镜像，只是 command 不同）：

```yaml
  talent-mcp:
    image: compony-agents:local
    build: {context: ., dockerfile: docker/app/Dockerfile,
            args: {PYTHON_BASE_IMAGE: ${PYTHON_BASE_IMAGE:-public.ecr.aws/docker/library/python:3.12-slim}}}
    command: ["python", "-m", "compony_agents.subagents.talent.mcp.server"]
    environment:
      TALENT_MCP_HOST: 0.0.0.0
      TALENT_MCP_PORT: "8003"
      TALENT_DATABASE_URL: postgresql://${POSTGRES_USER:-admin}:${POSTGRES_PASSWORD:-123456}@postgres:5432/${TALENT_DB:-talents}
    expose: ["8003"]                       # 不发布宿主机端口
    networks: [talent-db, mcp-private]     # 仅内部网络：DB 侧 + LiteLLM 侧
    depends_on: {postgres: {condition: service_healthy}}
    healthcheck:
      test: ["CMD", "python", "-c", "import socket; socket.create_connection(('localhost', 8003), timeout=2).close()"]
      interval: 30s
      timeout: 5s
      retries: 3
```

网络约束：业务库 DSN 不发布宿主机端口；MCP 服务只进 `mcp-private`（LiteLLM 可达）与自己的 DB 网络——外部永远只能经 LiteLLM 鉴权层访问。

## 3. LiteLLM 上游：每业务一条（唯一的"集中配置"）

`config/litellm/config.yaml`：

```yaml
mcp_servers:
  resume_mcp:
    url: http://resume-mcp:8002/mcp
    transport: http
  talent_mcp:                              # ← 新增业务只加这一段
    url: http://talent-mcp:8003/mcp
    transport: http
```

LiteLLM 暴露 `/talent_mcp/mcp`，鉴权复用 `LITELLM_MASTER_KEY`（header `x-litellm-api-key`）。改完 `docker compose restart litellm`（config 是挂载文件，需重启加载）。

## 4. 业务侧接线（一处声明）

`subagents/talent/business.py`——连接 + allowlist 都在业务类里（env 由类型化 settings 解析，无配置文件）：

```python
class TalentBusiness(Business):
    name = "talent"
    description = "Talent pool search and management."
    memory_enabled = True
    mcp_server = "talent"
    mcp_tools = ("create_talent", "search_talents")

    def mcp_connection(self, settings):
        return {
            "mcpServers": {
                self.mcp_server: {
                    "url": settings.talent_mcp_url,  # → http://litellm:4000/talent_mcp/mcp
                    "headers": {"x-litellm-api-key": f"Bearer {settings.litellm_master_key}"},
                }
            }
        }
```

连接声明采用标准 `MCPConfig`（`mcpServers`）结构。基类 `Business.tools()` 会按
`memory_enabled` 与 `mcp_server`/`mcp_tools` 自动创建记忆工具，并通过
`langchain.mcp.MCPAdapter` 发现该 MCP 服务暴露的工具、按 `mcp_tools` allowlist 过滤后
作为普通 LangChain 工具传给领域 Agent，无需业务重复实现。

settings/.env.example/compose 相应加类型化字段 `talent_mcp_url`（默认 `http://localhost:4000/talent_mcp/mcp`）；无配置文件环节。

## 5. 两条消费路径（都要验证）

| 路径 | 用途 | 配置来源 |
| --- | --- | --- |
| Agent 工具调用 | Supervisor 委派后领域 Agent 查/写业务数据 | `business.mcp_connection()` → `langchain.mcp.MCPAdapter`（`Business.tools()` 自动加载并过滤 allowlist） |
| Workflow 内直连 | LangGraph 节点里入库（如 PDF 解析后 `create_resume`） | `<BIZ>_MCP_URL` env → repository 内用 `agents.mcp.load_mcp_tools(...)` + `MCPAdapter`（参照 `resume/mcp_repository.py`） |

## 6. 测试与验收

单测（不依赖真实服务）：

```python
# tests/test_talent_mcp.py
def test_talent_mcp_exposes_tools():
    tools = asyncio.run(server.build_server().list_tools())
    assert {t.name for t in tools} == {"create_talent", "search_talents"}
```

集成验收：

```bash
docker compose up -d --build talent-mcp && docker compose restart litellm
# 经代理探活：list_tools + 调一次 search
# （脚本模板见 docs/api/agent-protocol.md 手工验证段，换 URL 与工具名）
curl -s localhost:8000/agents | grep talent   # 业务已注册
# /agent 委派消息触发领域 Agent 调用 talent_mcp，观察 TOOL_CALL_START: talent_mcp
```

## 7. 边界清单（评审时对照）

- [ ] store 是业务库唯一读写点，Agent/协议服务器不直连
- [ ] MCP 服务无自证鉴权，靠 LiteLLM key + 内网隔离；不发布宿主机端口
- [ ] `TOOL_FUNCTIONS` 纯函数、Pydantic 校验在工具入口生效
- [ ] 连接声明与 allowlist 都收敛在 `business.py` 的业务类（`mcp_connection` + `mcp_tools`）
- [ ] 独立部署失败不影响其他业务（进程级隔离是每业务一服务的收益）
