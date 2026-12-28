# 请求与装配流程速查

- `api.py`：`register_agui_endpoint(app)` 注册 `POST /agent`，并提供 `/healthz`、`/agents`。
- `agui.py`：`create_agui_agent()` → `main_agent.create_main_graph()`（启动时组装一次）。
- `main_agent.py`：创建模型/PostgreSQL 资源，调用 `BusinessRegistry.assemble_supervisor()` 获取 subagents，交给 `create_deep_agent()`。
- `subagents/registry.py`：`BusinessRegistry` 筛选 `ENABLED_SUBAGENTS`、校验各业务声明、聚合同步/异步 subagents，并在装配期解析 `AsyncSubAgent` 的协议 URL/headers。
- `subagents/<biz>/business.py`：业务只声明 deepagents 原生 subagent 参数或数组（`subagents` / `async_subagents`），互斥；`create_subagents()` / `create_async_subagents()` 返回。
- `protocol_server/`：每个 async subagent 的 `graph_id` 对应 `protocol_server/servers/` 中一个独立服务器定义；`python -m compony_agents.protocol_server <graph_id>` 启动对应进程。
