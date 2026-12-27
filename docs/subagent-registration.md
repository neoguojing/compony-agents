# Subagent 注册流程（代码走读）

本文说明一个业务从"目录"到"Supervisor 可委派"的完整注册链路，全部引用仓库真实代码。新增业务的操作清单见[新增业务 Subagent 指南](./add-business.md)。

## 0. 总览：三层注册，代码即注册表

```text
subagents/registry.py: BUSINESSES = {NAME: business module}     ← ① 唯一注册点
        │
create_main_graph(settings)                                      ← ② 运行时装配
        ├── enabled_businesses(settings)        # ENABLED_SUBAGENTS 过滤
        ├── business.tools(settings)            # 领域专属工具（memory + MCP 代理）
        ├── business.workflow_subagents(...)    # 同步 CompiledSubAgent（LangGraph）
        ├── business.async_subagents(settings)  # 异步 AsyncSubAgent dict
        └── create_domain_subagents(...)        # agent.md/skills/记忆文件 挂载
        │
create_deep_agent(subagents=[*sync, *additional, *async])        ← ③ deepagents 原生消费
```

## 1. 业务声明：`subagents/<biz>/business.py`

以 resume 为例（`src/compony_agents/subagents/resume/business.py`），一个模块提供五段声明 + 五个工厂：

```python
NAME = "resume"                       # = 目录名 = agent.md 所在域
MEMORY_ENABLED = True                 # 是否注入 resume_remember/recall_memory
WORKFLOW_SUBAGENTS = {"resume.pdf_parse": "resume_parser", ...}   # workflow id → 子 Agent 名
ASYNC_ASSISTANTS = [{"name": "resume-async-pdf-parse",
                     "description": "...", "graph_id": "resume.pdf_parse"}, ...]
MCP_SERVER = "resume"                 # MCP server 名（代理工具名 = resume_mcp）
MCP_TOOLS = ["create_resume", "get_resume", "search_resumes", ...]   # allowlist

def tools(settings) -> list:                     # 领域 Agent 专属工具
def workflow_subagents(model, *, checkpointer)   # 同步 compiled 子图
def task_handlers(model, checkpointer)           # 异步 graph handler（协议服务器用）
def async_subagents(settings) -> list[AsyncSubAgent]
def build_mcp_server()                           # 业务自己的 FastMCP（见 mcp-server-guide）
```

`async_subagents()` 返回 deepagents 官方原生 dict（`src/.../business.py`）：

```python
from deepagents import AsyncSubAgent

spec = {
    "name": assistant["name"],
    "description": assistant["description"],
    "graph_id": assistant["graph_id"],  # == workflow id == 协议服务器 assistant_id
}
if url := settings.agent_protocol_url:  # 未配置 URL → 整体省略 async 能力
    spec["url"] = url
if key := settings.protocol_api_key:
    spec["headers"] = {"Authorization": f"Bearer {key}"}
```

## 2. 注册表：`subagents/registry.py`（唯一手工改动点）

```python
from compony_agents.subagents.resume import business as resume_business

BUSINESSES: dict[str, ModuleType] = {resume_business.NAME: resume_business}


def enabled_businesses(settings):  # ENABLED_SUBAGENTS="*" 或 "resume,talent"
    ...  # 未知 id → LookupError，装配期显式失败
```

没有 manifest、没有动态导入、没有扫描发现——加业务 = 加一个 `business.py` + 在这里登记一行。

## 3. Supervisor 装配：`agents/main_agent.py:create_main_graph`

关键代码（节选）：

```python
businesses = enabled_businesses(settings)
# 异步：deepagents 原生 AsyncSubAgent（中间件自动注入 start/check/update/cancel/list_async_task）
async_specs = [spec for b in businesses for spec in b.async_subagents(settings)]
# 同步：业务工具 + 领域 workflow 子图
for business in businesses:
    selected_domain_tools.setdefault(business.NAME, []).extend(business.tools(settings))
    workflow_subagents_by_domain[business.NAME] = business.workflow_subagents(model, checkpointer=...)
subagents = [
    *create_domain_subagents(            # agent.md/skills/memory 文件挂载 + RunnableLambda 包装
        config_dir=..., tools_by_domain=selected_domain_tools,
        subagents_by_domain=workflow_subagents_by_domain,
        enabled_domains=[b.NAME for b in businesses]),
    *(additional_subagents or []),
    *async_specs,
]
return create_deep_agent(model=model, subagents=subagents,
                         middleware=[*supervisor_limits(settings), *(middleware or [])], ...)
```

装配期规则：

- 子 Agent 名重复 → `ValueError`（sync/async 混在一起查重）；
- `AGUI_AGENT_DOMAIN` 只是优先提示；不在启用业务里时回退第一个；显式 `domain=` 指定未启用业务 → `LookupError`；
- 护栏：Supervisor 全局帽 + `start_async_task`(3/轮) + `task`(5/轮)（`agents/guardrails.py`）。

## 4. 领域 Agent 构建：`agents/runtime.py`

`create_domain_subagents` 扫描 `settings.agent_config_dir`（默认包内 `subagents/`）下的 `*/agent.md`，为每个业务：

1. `create_domain_agent(domain, tools=..., additional_subagents=workflow子图)`：
   - prompt = `agent.md` 内容；skills = `skills/*/`（挂载为 `/skills/<name>/SKILL.md`）；
   - 工具只注入本领域（隔离）；MCP 代理工具受 `business.MCP_TOOLS` allowlist；
   - 领域护栏：全局帽 + `<server>_mcp` 分工具帽（`MCP_TOOL_RUN_LIMIT`，默认 3/轮）。
2. `_with_agent_files(agent, files)` 包装成 `RunnableLambda(func=invoke, afunc=ainvoke)`：
   - **必须带 afunc**：父图 checkpointer 是异步实现，deepagents `atask` 走 `ainvoke`，缺 afunc 会落入同步分支炸 `NotImplementedError`（历史教训，有回归测试）。

## 5. 异步侧：协议服务器如何认识这些 graph

`protocol_server/server.py:build_production_app()`：

```python
business_modules = protocol_businesses(settings)  # PROTOCOL_BUSINESSES=resume,talent
registry.update(business.task_handlers(model, resources.checkpointer))
# registry: {"resume.pdf_parse": handler, "resume.batch_parse": handler}
```

Supervisor 的 `start_async_task(graph_id=...)` → POST `/threads/{id}/runs`（`assistant_id=graph_id`）→ handler 执行同一批 graph。**同步与异步跑的是同一份业务代码**，只是宿主进程不同。

## 6. 验证清单（每个新业务照做）

```bash
make check                              # 业务 surface 契约测试自动遍历 BUSINESSES
curl -s localhost:8000/agents           # domain/skills/subagents/async_subagents 齐全
# 同步委派：/agent 发一条明确委派消息，观察 TOOL_CALL_START: task
# 异步：见 docs/protocol-server-guide.md 的手工 run 流程
```

相关文档：[协议服务器部署](./protocol-server-guide.md) · [业务 MCP 构建](./mcp-server-guide.md) · [新增业务总览](./add-business.md)
