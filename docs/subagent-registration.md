# Subagent 注册流程（代码走读）

本文说明一个业务从"目录"到"Supervisor 可委派"的完整注册链路，全部引用仓库真实代码。新增业务的操作清单见[新增业务 Subagent 指南](./add-business.md)。

## 0. 总览：三层注册，代码即注册表

```text
subagents/registry.py: BusinessRegistry(BUSINESS_CLASSES)       ← ① 唯一注册点/工厂
        ├── 实例化 Business 子类 + enabled_businesses() 启用筛选
        └── assemble_supervisor(): 校验声明 + 聚合 subagents + 解析异步协议传输
        │
main_agent.py: create_main_graph(settings)                      ← ② 运行时装配
        └── get_registry().assemble_supervisor(settings, model, checkpointer=...)
        │
create_deep_agent(subagents=subagents, ...)                     ← ③ 原生消费
```

每个业务只能选择同步或异步一种注册模式；业务内混用会在装配时失败。

## 1. 业务声明：`subagents/<biz>/business.py`

以 `src/compony_agents/subagents/resume/business.py` 为例：`ResumeSyncBusiness` 演示同步 `CompiledSubAgent`，`ResumeAsyncBusiness` 演示异步 `AsyncSubAgent`（默认注册的是异步类，别名 `ResumeBusiness`）。业务类示例：

```python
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


ResumeBusiness = ResumeAsyncBusiness  # 默认注册的别名
```

默认注册的 resume 只声明异步 subagents，因此不装配同步 subagent（同文件的 `ResumeSyncBusiness` 是同步示例，未在 `BUSINESS_CLASSES` 登记）；业务直接声明 deepagents 原生
`AsyncSubAgent` 数组（`name`/`description`/`graph_id`/`url`/`headers`/`mode`/`update_strategy`/`webhook`/`notify_parent`），
`Business.create_async_subagents()` 原样返回声明，不含任何协议服务信息。协议传输字段由
`BusinessRegistry.aggregate_async_subagents()` 在装配 Supervisor 时注入：业务显式声明的
`url` 优先（`url=""` 强制 ASGI），否则按 `<BIZ>_PROTOCOL_URL > AGENT_PROTOCOL_URL`
解析；`PROTOCOL_API_KEY` 转为 `Authorization: Bearer <key>` 默认头，
显式 `headers` 合并覆盖。

## 2. 注册表工厂：`subagents/registry.py`（唯一手工改动点）

`BusinessRegistry` 是工厂类，负责实例化全部登记的业务、按配置筛选校验，并把各业务的
同步/异步 subagents 聚合成装配面：

```python
from compony_agents.subagents.business import Business
from compony_agents.subagents.resume.business import ResumeBusiness

BUSINESS_CLASSES: tuple[type[Business], ...] = (ResumeBusiness,)
BUSINESS_REGISTRY = BusinessRegistry(BUSINESS_CLASSES)

# 工厂方法：
# BUSINESS_REGISTRY.enabled_businesses(settings)      # ENABLED_SUBAGENTS="*" 或 "resume,talent"
# BUSINESS_REGISTRY.synchronous_businesses(businesses)
# BUSINESS_REGISTRY.aggregate_sync_subagents(businesses, model, checkpointer=...)
# BUSINESS_REGISTRY.aggregate_async_subagents(businesses, settings)
# BUSINESS_REGISTRY.assemble_supervisor(settings, model, ...)  # 统一装配入口
```

没有 manifest、没有动态导入、没有扫描发现——加业务 = 加一个 `Business` 子类（放在
`subagents/<biz>/business.py`）+ 在 `BUSINESS_CLASSES` 登记一行。

## 3. Supervisor 装配：`main_agent.py:create_main_graph`

`main_agent` 只负责模型/资源/checkpointer 装配与最终 `create_deep_agent`；所有业务筛选、
组合与 subagent 聚合都由 `BusinessRegistry.assemble_supervisor()` 完成：

```python
# main_agent.py（简化后）
subagents = get_registry().assemble_supervisor(
    settings, model,
    checkpointer=resolved_checkpointer,
)
return create_deep_agent(model=model, system_prompt=MAIN_AGENT_PROMPT,
                         subagents=subagents,
                         middleware=list(middleware or []), ...)
```

`BusinessRegistry.assemble_supervisor()` 内部完成：`enabled_businesses` 筛选与逐业务
`business.validate()`；同步/异步业务拆分；分别调用各业务
的 `create_subagents()` / `create_async_subagents()` 聚合 subagents，异步侧在装配期解析
协议 URL/headers，并做全局名称查重。Registry 只做聚合与传输解析，不构建业务 graph，
也不读取 `agent.md`。

装配期规则：

- `Business` 提供创建接口抽象：`create_subagents(model, checkpointer)` 返回同步原生
  `SubAgent`/`CompiledSubAgent` 数组；`create_async_subagents()` 原样返回
  `async_subagents` 数组，协议 URL/headers 由 Registry 装配期解析。子类通常直接声明数组或覆写 `create_*` 钩子；
- 同一业务同时声明同步 `subagents` 与异步 `async_subagents` → 装配期 `ValueError`；
- 子 Agent 名重复 → `ValueError`（所有业务统一查重）；

## 4. 子 Agent 构建：`Business.create_subagents`

`Business.create_subagents(model, checkpointer=...)` 直接返回该业务的同步子 Agent 列表：

1. 同步业务直接声明 deepagents 原生 `SubAgent` / `CompiledSubAgent` dict 数组（`Business.subagents`），或覆写 `create_subagents()` 动态构造；
2. 异步业务声明原生 `AsyncSubAgent` dict 数组（`Business.async_subagents`），`create_async_subagents()` 原样返回；`BusinessRegistry.aggregate_async_subagents()` 解析协议 url/headers。

## 5. 异步侧：协议服务器如何认识这些 graph

协议服务与业务类解耦：`protocol_server/interface.py`/`server.py` 提供公共接口与通用端点；`protocol_server/servers/` 为每个业务提供独立服务器模块与进程入口（`ResumePdfParseServer` 等），`protocol_server/servers/__init__.py` 的 `SERVERS` 仅做执行层 `graph_id` 登记（懒加载，避免进程启动时导入其他业务）：

```python
server = get_server(graph_id)               # protocol_server/servers/__init__.py
handler = server.create_handler(model, resources.checkpointer, settings)
# 一个业务进程只托管自己的 graph_id；assistant_id 必须等于它
python -m compony_agents.protocol_server.servers.resume_pdf_parse
```

Supervisor 的 `start_async_task(graph_id=...)` → POST `/threads/{id}/runs`（`assistant_id=graph_id`）→ 该业务进程的 handler 执行对应异步图。新增 async subagent 时提供独立 server 模块入口并在 `protocol_server/servers/__init__.py` 登记，Compose 增加独立服务块；业务类只声明 `async_subagents`，不创建协议服务。

## 6. 验证清单（每个新业务照做）

```bash
make check                              # 业务 surface 契约测试自动遍历 BUSINESS_REGISTRY.businesses
curl -s localhost:8000/agents           # agents 只列同步业务；async_subagents 列异步业务
# 同步业务：/agent 发明确委派消息，观察 TOOL_CALL_START: task
# 异步业务：见 docs/protocol-server-guide.md 的手工 run 流程
```

相关文档：[协议服务器部署](./protocol-server-guide.md) · [业务 MCP 构建](./mcp-server-guide.md) · [新增业务总览](./add-business.md)
