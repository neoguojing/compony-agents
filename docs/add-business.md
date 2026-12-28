# 新增业务 Subagent 指南

本文以现有 `resume` 业务为例，说明新增一个业务需要创建哪些目录、代码和注册。平台采用 **deepagents 原生 subagent 模式**：Supervisor 直接持有业务声明的 subagents，代码即注册表，无 manifest 动态加载。

## 装配层次

```text
Supervisor（create_main_graph → create_deep_agent）
  ├── 同步业务：本地 SubAgent / CompiledSubAgent（可含 skills 与 MCP 客户端包装）
  └── 异步业务：AsyncSubAgent → 每个 graph_id 专属的 Agent Protocol server

MCP：业务自建 FastMCP（可选）独立成服务部署，LiteLLM 为每个业务各配一条 mcp_servers 上游
```

每个业务必须二选一，不能同时提供同步与异步 subagent 数组。业务类声明同步
`subagents`（deepagents 原生 `SubAgent`/`CompiledSubAgent` dict 数组）或异步
`async_subagents`（原生 `AsyncSubAgent` dict 数组）；两者不能同时非空。`resume/business.py`
同时给出同步示例 `ResumeSyncBusiness` 与异步示例 `ResumeAsyncBusiness`，默认登记的是异步类，
因此 Supervisor 只看到它的 AsyncSubAgent。

## 1. 建立业务目录（一切自包含）

新业务 `talent` 的目录布局：

```text
src/compony_agents/subagents/talent/
├── __init__.py
├── agent.md              # 业务 prompt（可选）
├── skills/<name>/SKILL.md  # 可选：技能指令（自动挂载）
├── business.py           # ★ 业务类 TalentBusiness(Business)（见 §2）
├── <code>.py             # 领域 Python 逻辑：models/validation/workflow/…
└── mcp/                  # 可选：本业务的独立 MCP server
    ├── __init__.py
    ├── server.py         # FastMCP 实例 + build_server() 工厂
    └── store.py          # 业务存储（自己库自己读写）
```

约定：目录名 = 业务 id = 业务类的 `name`；业务声明与子 agent 构建入口收敛在
`business.py` 的业务类里，prompt/skills/业务代码/MCP server 全部收在这一个目录，
**不再有** `config/modules`、`config/domains`、`mcp_servers/` 等分散位置。

## 2. business.py 声明面（Business 子类）

```python
from deepagents import AsyncSubAgent

from compony_agents.subagents.business import Business


class TalentBusiness(Business):
    name = "talent"
    description = "Talent pool search and management."
    subagents = (
        {
            "name": "research-agent",
            "description": "Used to research more in depth questions",
            "system_prompt": "You are a great researcher",
            "tools": [internet_search],
            "model": "openai:gpt-6.1-sol",
        },
        # CompiledSubAgent 同理：直接放入 {"name", "description", "runnable"}
    )

    def create_subagents(self, model, *, checkpointer=None) -> list: ...  # 需要运行时构图时覆写


class TalentAsyncBusiness(Business):
    name = "talent_async"
    description = "Background talent jobs."
    async_subagents = (
        AsyncSubAgent(
            name="talent-async-screen",
            description="Screen one talent profile.",
            graph_id="talent_async.screen",
        ),
    )
```

返回 `CompiledSubAgent` 的同步业务可覆写 `create_subagents(model, checkpointer)`，把编译好的 LangGraph workflow 包装为 `{"name", "description", "runnable"}`（参考 `ResumeSyncBusiness`）。

`Business` 基类提供 `create_subagents(model, checkpointer)`（返回同步 `subagents` 数组，
可覆写为动态构造 `CompiledSubAgent`）与 `create_async_subagents()`（原样返回
`async_subagents`；协议 URL/headers 由 `BusinessRegistry` 在装配期解析），以及 `validate()`。
`SubagentSpec` 已移除，业务直接构造 deepagents 原生 subagent 数组；异步业务只声明
`async_subagents`，不创建协议服务（协议服务见 §5）。

Supervisor 侧无需感知业务细节：`create_main_graph` 根据业务声明装配同步 `SubAgent`/`CompiledSubAgent` 或异步 `AsyncSubAgent`，互斥注册。异步模式下 deepagents 自动给 Supervisor 注入 `start/check/update/cancel/list_async_task` 五工具。

## 3. MCP 解耦

Business 只描述 subagent（并可按示例以 `MCPAdapter` 作为 MCP 客户端在 subagent 包装内发现工具）；
MCP 服务端（FastMCP 服务）保持独立进程/独立部署，不出现在 Business 类（无 `build_mcp_server`/
`mcp_server`/`mcp_connection` 等）。连接地址由 subagent 自身从环境变量或业务命名空间配置读取。
详见 [mcp-server-guide.md](./mcp-server-guide.md)。

## 4. 注册业务（唯一改动点）

```python
# src/compony_agents/subagents/registry.py
from compony_agents.subagents.resume.business import ResumeBusiness
from compony_agents.subagents.talent.business import TalentBusiness

BUSINESS_CLASSES = (ResumeBusiness, TalentBusiness)
BUSINESS_REGISTRY = BusinessRegistry(BUSINESS_CLASSES)  # 工厂：实例化 + 聚合
```

部署可用 `ENABLED_SUBAGENTS=resume,talent` 过滤；未知 id 启动即报错。`/agents` 端点可校验发现结果（同步 `agents`、每业务的 `async_subagents` 名单）。

## 5. 每业务一个 Agent Protocol server

每个 AsyncSubAgent 对应 `protocol_server/servers/` 中一个独立服务器定义（按 `graph_id` 登记；如 `ResumePdfParseServer`），并部署为独立进程：`PROTOCOL_GRAPH_ID=talent.screen`（或 CLI 参数 `python -m compony_agents.protocol_server talent.screen`）。Compose 为每个 async subagent 复制一个 `agent-server` 服务块（同镜像，不同 `PROTOCOL_GRAPH_ID`/端口，见 compose 中 `agent-server` 的注释）；Supervisor 端通过 `TALENT_PROTOCOL_URL` 或 `AGENT_PROTOCOL_URL` 配置该实例 URL。详见 [protocol-server-guide.md](./protocol-server-guide.md)。

## 6. 启动与验证清单

1. 目录名 = 业务类 `name`；如使用 prompt 文件，`agent.md` 放在业务目录内。
2. `make check`（含 `tests/test_business.py` 与 `tests/test_subagents_registry.py` 的业务 surface 契约测试——新业务会被自动遍历校验）。
3. 起服务后 `GET /agents`：按所选模式检查同步 `agents` 或异步 `async_subagents`。
4. `make run-resume-mcp` 式启动新业务 MCP 后，用 MCP 客户端经 LiteLLM 代理调一个工具（新业务需在 litellm config 添加上游）。
5. `python -m compony_agents.protocol_server talent.screen` 后 `POST /threads` + `POST /threads/{id}/runs`（assistant_id=graph_id）跑通一次真实执行。
6. 端到端：`/agent` 里验证该业务唯一的注册模式（同步委派或异步任务）。

## 7. 语义边界（与官方文档对齐）

- 同步业务使用 deepagents 原生 `SubAgent`（声明式）或 `CompiledSubAgent`（本地编译 graph，可包装任意 LangGraph workflow），父图内执行、无独立部署；异步业务不注册同步入口。
- 异步走官方 `AsyncSubAgent` + Agent Protocol server（本仓库自建实现 `protocol_server/`，非 LangGraph Platform 商业组件；每个 async subagent 一个独立实例）。run 生命周期 pending→running→success/error/cancelled，持久化在 `agent_platform.protocol_threads/protocol_runs`。
- 业务内的多步骤/批量并发逻辑由该业务自己的 LangGraph workflow 或 subagent 实现，平台不要求专门的执行模式声明。
