# Subagent 注册流程（代码走读）

本文说明一个业务从"目录"到"Supervisor 可委派"的完整注册链路，全部引用仓库真实代码。新增业务的操作清单见[新增业务 Subagent 指南](./add-business.md)。

## 0. 总览：三层注册，代码即注册表

```text
subagents/registry.py: BUSINESSES = {name: Business instance}   ← ① 唯一注册点
        │
create_main_graph(settings)                                      ← ② 运行时装配
        ├── enabled_businesses(settings)        # ENABLED_SUBAGENTS 过滤
        ├── 同步业务 → tools + workflow_subagents + create_domain_subagents
        └── 异步业务 → async_subagents(settings) # AsyncSubAgent dict
        │
create_deep_agent(subagents=[*sync businesses, *async businesses]) ← ③ 原生消费
```

每个业务只能选择同步或异步一种注册模式；业务内混用会在装配时失败。

## 1. 业务声明：`subagents/<biz>/business.py`

以异步-only 的 resume 为例（`src/compony_agents/subagents/resume/business.py`），业务是一个类：

```python
class ResumeBusiness(Business):
    name = "resume"
    description = "Resume intake, parsing, search, and candidate management."
    subagents = (
        SubagentSpec(name="resume_parser", mode="workflow", background=True, ...),
    )
    mcp_server = "resume"
    mcp_tools = ("create_resume", ...)

    def mcp_connection(self, settings): ...
    def task_handlers(self, model, checkpointer): ...
```

全部 `background=True` 即异步-only；同步业务则全部使用 `background=False`。
`workflow_map` 与 `async_assistants` 是从 `subagents` 派生的属性。resume 因此不装配
同步领域 Agent；基类的 `async_subagents(settings)` 返回 deepagents 官方原生 dict：

```python
from deepagents import AsyncSubAgent

spec = {
    "name": assistant["name"],
    "description": assistant["description"],
    "graph_id": assistant["graph_id"],  # == workflow id == 协议服务器 assistant_id
}
if url := settings.business_protocol_url("resume"):  # 按业务优先级解析 carrier URL
    spec["url"] = url
if key := settings.protocol_api_key:
    spec["headers"] = {"Authorization": f"Bearer {key}"}
```

## 2. 注册表：`subagents/registry.py`（唯一手工改动点）

```python
from compony_agents.subagents.business import Business
from compony_agents.subagents.resume.business import ResumeBusiness

BUSINESS_CLASSES: tuple[type[Business], ...] = (ResumeBusiness,)
BUSINESSES: dict[str, Business] = {
    business.name: business
    for business in (business_class() for business_class in BUSINESS_CLASSES)
}


def enabled_businesses(settings):  # ENABLED_SUBAGENTS="*" 或 "resume,talent"
    ...  # 未知 id → LookupError，装配期显式失败
```

没有 manifest、没有动态导入、没有扫描发现——加业务 = 加一个 `Business` 子类（放在
`subagents/<biz>/business.py`）+ 在这里登记一行。

## 3. Supervisor 装配：`agents/main_agent.py:create_main_graph`

关键代码（节选）：

```python
businesses = enabled_businesses(settings)
# 异步：deepagents 原生 AsyncSubAgent
async_specs = [spec for b in businesses for spec in b.async_subagents(settings)]
# 同步业务才注册领域 Agent、工具和同步子图；异步业务不进入这个集合。
for business in synchronous_businesses(businesses):
    selected_domain_tools.setdefault(business.name, []).extend(business.tools(settings))
    built = business.workflow_subagents(model, checkpointer=...)
    business.validate_sync_graphs({item["name"] for item in built})
    workflow_subagents_by_domain[business.name] = built
subagents = [
    *create_domain_subagents(            # 仅同步业务
        config_dir=..., tools_by_domain=selected_domain_tools,
        subagents_by_domain=workflow_subagents_by_domain,
        enabled_domains=[b.name for b in synchronous_businesses(businesses)]),
    *async_specs,
]
return create_deep_agent(model=model, subagents=subagents,
                         middleware=list(middleware or []), ...)
```

装配期规则：

- 同一业务的声明混用 `background=True/False` → 装配期 `ValueError`；
- 子 Agent 名重复 → `ValueError`（所有业务统一查重）；
- `AGUI_AGENT_DOMAIN` 只对同步业务设置默认偏好；异步-only 业务不能作为同步 domain 指定；
- 显式 `domain=` 指定未启用的同步业务 → `LookupError`。

## 4. 领域 Agent 构建：`agents/runtime.py`

`create_domain_subagents` 扫描 `settings.agent_config_dir`（默认包内 `subagents/`）下的 `*/agent.md`，为每个业务：

1. `create_domain_agent(domain, tools=..., additional_subagents=workflow子图)`：
   - prompt = `agent.md` 内容；skills = `skills/*/`（挂载为 `/skills/<name>/SKILL.md`）；
   - 工具只注入本领域（隔离）；MCP 工具由 `langchain.mcp.MCPAdapter` 发现并按业务类 `mcp_tools` allowlist 过滤。
2. `_with_agent_files(agent, files)` 包装成 `RunnableLambda(func=invoke, afunc=ainvoke)`：
   - **必须带 afunc**：父图 checkpointer 是异步实现，deepagents `atask` 走 `ainvoke`，缺 afunc 会落入同步分支炸 `NotImplementedError`（历史教训，有回归测试）。

## 5. 异步侧：协议服务器如何认识这些 graph

`protocol_server/server.py:build_production_app()`：

```python
businesses = protocol_businesses(settings)  # PROTOCOL_BUSINESSES=resume,talent
registry.update(
    build_handler_registry(
        businesses,
        lambda business: business.task_handlers(model, resources.checkpointer),
    )
)
# registry: {"resume.pdf_parse": handler}
```

Supervisor 的 `start_async_task(graph_id=...)` → POST `/threads/{id}/runs`（`assistant_id=graph_id`）→ handler 执行业务声明的异步图。异步业务不会再把同一能力同步注册到领域 Agent 中。

## 6. 验证清单（每个新业务照做）

```bash
make check                              # 业务 surface 契约测试自动遍历 BUSINESSES
curl -s localhost:8000/agents           # agents 只列同步业务；async_subagents 列异步业务
# 同步业务：/agent 发明确委派消息，观察 TOOL_CALL_START: task
# 异步业务：见 docs/protocol-server-guide.md 的手工 run 流程
```

相关文档：[协议服务器部署](./protocol-server-guide.md) · [业务 MCP 构建](./mcp-server-guide.md) · [新增业务总览](./add-business.md)
