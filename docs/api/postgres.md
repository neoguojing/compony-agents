# postgres 服务接口（数据库）

来源：`compose.yaml`、`persistence.py`、`protocol_server/store.py`、`subagents/resume/mcp/store.py`。

无 HTTP 接口；客户端为 PostgreSQL wire protocol（5432）。Compose 将其端口仅绑定到宿主机 loopback（`127.0.0.1:5432`，供本机开发连接，不对外网开放）；容器间经 Compose `default` / `resume-private` / `resume-db` 网络访问。

## 连接

| 消费者 | DSN 环境变量 | 逻辑库 |
| --- | --- | --- |
| app / agent-server | `DATABASE_URL` | `agent_platform` |
| resume-mcp（业务 MCP 服务） | `RESUME_DATABASE_URL` | `resumes` |

同一实例、同一账号（`POSTGRES_USER=admin` / `POSTGRES_PASSWORD`，默认值仅限本地开发）。库的创建：`resumes` 由 `POSTGRES_DB` 随容器首建；`agent_platform` 由挂载脚本 `docker/postgres/init/01-create-agent-platform.sql` 创建。healthcheck 为 `pg_isready -U $POSTGRES_USER -d $POSTGRES_DB`（只探测 `resumes`；init 脚本在 healthy 前已执行完）。

## 表归属

| 库 | 表 | 写入方 | 说明 |
| --- | --- | --- | --- |
| `agent_platform` | LangGraph checkpoint 表组 | `AsyncPostgresSaver`（langgraph 官方建表/维护） | 会话与 graph 执行状态，跨请求恢复 |
| `agent_platform` | Store 表组 | `PostgresStore`（langgraph 官方建表/维护） | LangGraph 长期存储 |
| `agent_platform` | `protocol_threads` / `protocol_runs` | 协议服务器自建（`protocol_server/store.py`，启动自动建表） | AsyncSubAgent 后台 run 的 thread 状态、messages/values、run 生命周期（pending/running/success/error/cancelled）与 error |
| `resumes` | `resumes` | 仅 resume-mcp 服务（`PostgresResumeStore`） | 简历业务记录；Agent 侧必须经 MCP 工具访问 |

## 注意

- Compose 网络不做库级隔离：app/agent-server 物理上也能连 `resumes`，靠代码约定不直连；强隔离需独立角色或实例（见 architecture.md）。
- 数据卷 `resume-postgres-data`；`docker compose down -v` 会删除。旧 volume 不重放 init 脚本，凭据/建库需手工对齐（见 develop.md）。
- 集成测试用独立 `RESUME_TEST_DATABASE_URL`，勿指向有数据实例。
