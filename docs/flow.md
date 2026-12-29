# 请求与装配流程速查

- `api.py`：`register_agui_endpoint(app)` 注册 `POST /agent`，并提供 `/healthz`、`/agents`。
- `agui.py`：`create_agui_agent()` → `main_agent.create_main_graph()`（启动时组装一次）。
- `main_agent.py`：创建模型/PostgreSQL 资源，调用 `BusinessRegistry.assemble_supervisor()` 获取 subagents，交给 `create_deep_agent()`。
- `subagents/registry.py`：`BusinessRegistry` 筛选 `ENABLED_SUBAGENTS`、校验各业务声明、聚合同步/异步 subagents，并在装配期解析 `AsyncSubAgent` 的协议 URL/headers。
- `subagents/<biz>/business.py`：业务只声明 deepagents 原生 subagent 参数或数组（`subagents` / `async_subagents`），互斥；`create_subagents()` / `create_async_subagents()` 返回。
- `protocol_server/`：`interface.py`/`server.py` 是公共协议接口与框架；每个业务在 `protocol_server/servers/<name>.py` 定义自己的 `SubagentServer` 并提供独立进程入口（`python -m compony_agents.protocol_server.servers.<name>`），`servers/__init__.py` 的 `SERVERS` 仅做执行层 `graph_id` 登记。
