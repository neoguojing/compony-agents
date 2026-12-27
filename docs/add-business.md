# 新增业务 Subagent 指南

本文以现有 `resume` 业务为例，说明新增一个业务需要创建哪些目录、代码和注册。平台采用 **deepagents 原生 subagent 模式**：Supervisor 直接持有子 Agent spec，代码即注册表，无 manifest 动态加载。

## 装配层次

```text
Supervisor（create_main_graph → create_deep_agent）
  ├── 同步子 Agent：业务领域 Agent（deepagents 型，含 skills/memory/MCP 工具）
  │     └── 可选 CompiledSubAgent：领域内 LangGraph workflow（校验/分支/重试/批量 fan-out）
  └── 异步子 Agent：AsyncSubAgent spec → 业务专属 Agent Protocol server
        └── 后台运行同一批 workflow graph（durable run，供 start/check/cancel_async_task 调用）

MCP：业务自建 FastMCP（可选）独立成服务部署，LiteLLM 为每个业务各配一条 mcp_servers 上游
```

## 1. 建立业务目录（一切自包含）

新业务 `talent` 的目录布局：

```text
src/compony_agents/subagents/talent/
├── __init__.py
├── agent.md              # 领域 Agent 的 prompt（运行时由 agents/registry 发现）
├── skills/<name>/SKILL.md  # 可选：技能指令（自动挂载）
├── business.py           # ★ 唯一声明入口（见 §2）
├── <code>.py             # 领域 Python 逻辑：models/validation/workflow/…
└── mcp/                  # 可选：本业务的独立 MCP server
    ├── __init__.py
    ├── server.py         # FastMCP 实例 + build_server() 工厂
    └── store.py          # 业务存储（自己库自己读写）
```

约定：目录名 = 业务 id = `business.NAME`；prompt/skills/MCP 连接声明/代码/MCP server 全部收在这一个目录，**不再有** `config/modules`、`config/domains`、`mcp_servers/` 等分散位置。

## 2. business.py 声明面（必须实现）

```python
NAME = "talent"
DESCRIPTION = "Talent pool search and management."
MEMORY_ENABLED = True  # 是否注入 talent_remember/recall_memory
WORKFLOW_SUBAGENTS = {"talent.screen": "talent_screen"}  # workflow_id → 同步子 Agent 名
ASYNC_ASSISTANTS = [  # 本业务协议服务器承载的后台 graph
    {"name": "talent-async-screen", "description": "...", "graph_id": "talent.screen"},
]
MCP_SERVER = "talent"  # MCP server 名（代理工具名 = talent_mcp）
MCP_TOOLS = ["search_talents"]  # 领域 Agent 的工具 allowlist


def tools(settings) -> list: ...  # 领域 Agent 专属工具（memory + mcp proxy）
def workflow_subagents(model, *, checkpointer=None) -> list: ...  # 同步 compiled 子 Agent
def task_handlers(model, checkpointer) -> dict[str, handler]: ...  # async: graph_id→async fn
def async_subagents(settings) -> list: ...  # AsyncSubAgent dict（url 取 AGENT_PROTOCOL_URL）
def mcp_connection(settings) -> dict: ...  # {transport, url, headers}，值取类型化 settings
def build_mcp_server(): ...  # 返回 FastMCP 实例，独立服务部署用
```

`async_subagents()` 直接返回 deepagents 原生 dict：

```python
from deepagents import AsyncSubAgent

AsyncSubAgent(
    name="talent-async-screen",
    description="Screen talents in the background.",
    graph_id="talent.screen",
    url=settings.agent_protocol_url,  # 省略则按 ASGI 同进程语义
)
```

Supervisor 侧无需感知：`create_main_graph` 遍历注册表，把同步领域 Agent 与异步 spec 一并传入 `create_deep_agent(subagents=[...])`。异步模式下 deepagents 自动给 Supervisor 注入 `start/check/update/cancel/list_async_task` 五工具，`AGENT_PROTOCOL_URL` 未配置时则完全省略（不出现相关工具与提示词）。

## 3. MCP 声明与部署

- 连接声明在代码里：`business.mcp_connection(settings)` 返回 `{transport, url, headers}`；env 由类型化 settings 解析，**不使用配置文件**。详见 [mcp-server-guide.md](./mcp-server-guide.md)。
- 业务自建 MCP server 在 `mcp/server.py` 定义工具并以独立服务部署：`python -m compony_agents.subagents.talent.mcp.server`（compose 复制一个服务块 + 在 `config/litellm/config.yaml` 增加一条 `mcp_servers.talent_mcp.url` 指到该服务）。进程隔离、独立伸缩、按业务授权都在这一层完成。
- Compose 中 `app`、`agent-server`、各业务 `*-mcp` 共用 `docker/app/Dockerfile` 构建的运行时镜像；该 Dockerfile 的默认 `CMD` 启动 API。`agent-server` 和 MCP 服务分别通过各自的 Compose `command` 覆盖默认 `CMD`，启动 `compony_agents.protocol_server` 或业务 MCP 模块，不需要重复维护 Dockerfile。
- 领域 Agent 只能看到 `MCP_TOOLS` allowlist；Agent 不直连业务库。

## 4. 注册业务（唯一改动点）

```python
# src/compony_agents/subagents/registry.py
from compony_agents.subagents.talent import business as talent_business

BUSINESSES = {
    resume_business.NAME: resume_business,
    talent_business.NAME: talent_business,
}
```

部署可用 `ENABLED_SUBAGENTS=resume,talent` 过滤；未知 id 启动即报错。`/agents` 端点可校验发现结果（含每个业务的 `async_subagents` 名单）。

## 5. 每业务一个 Agent Protocol server

`protocol_server` 以 `PROTOCOL_BUSINESSES=talent`（逗号分隔可托管多个业务，`*` 可托管全部）选择加载哪些业务的 `task_handlers`。隔离部署时 Compose 为每个业务复制一个 `agent-server` 服务块（同镜像，不同 `PROTOCOL_BUSINESSES`，见 compose 中 `agent-server` 的注释），Supervisor 端通过 `TALENT_PROTOCOL_URL`、`PROTOCOL_SHARED_URL` 或 `AGENT_PROTOCOL_URL` 配置该实例 URL。

## 6. 启动与验证清单

1. 目录名 = `business.NAME`，`agent.md` 存在。
2. `make check`（含 `tests/test_subagents_registry.py` 的业务 surface 契约测试——新业务会被自动遍历校验）。
3. 起服务后 `GET /agents`：domain/skills/subagents/async_subagents 齐全。
4. `make run-resume-mcp` 式启动新业务 MCP 后，用 MCP 客户端经 LiteLLM 代理调一个工具（新业务需在 litellm config 添加上游）。
5. `PROTOCOL_BUSINESSES=talent python -m compony_agents.protocol_server` 后 `POST /threads` + `POST /threads/{id}/runs`（assistant_id=workflow id）跑通一次真实执行。
6. 端到端：`/agent` 里让 Supervisor 委派新业务（同步与异步各一次）。

## 7. 语义边界（与官方文档对齐）

- 同步领域 Agent 是 deepagents `CompiledSubAgent`：本地编译图、父图内执行、无独立部署。
- 异步走官方 `AsyncSubAgent` + Agent Protocol server（本仓库自建实现 `protocol_server/`，非 LangGraph Platform 商业组件；每业务一实例）。run 生命周期 pending→running→success/error/cancelled，持久化在 `agent_platform.protocol_threads/protocol_runs`。
- 批量 fan-out 仍是业务内部 LangGraph `Send`（可选 dynamic 形态），不是 Interpreter `task()`。
