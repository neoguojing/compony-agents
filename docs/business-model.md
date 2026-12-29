# 业务模型与系统架构

本文定义平台承载"业务"的模型，以及由此推导出的分层、目录结构和多业务编排规则。
它是评审口径：任何新增业务、任何平台改动，都应当能在这张模型里找到自己的位置；
找不到位置的设计即为越界。

## 1. 业务模型：五条公理

| # | 公理 | 含义 | 代码落点 |
|---|------|------|----------|
| A1 | **业务的承载与执行单位是 subagent** | 一个业务整体选择同步或异步注册，不把同一业务能力同时暴露为两种入口。同步 subagent 由 Supervisor 通过 `task` 委派；异步 subagent 由独立协议服务器后台执行。平台不认识"业务函数"、"业务接口"这类东西。 | `subagents/<biz>/business.py:Business.subagents` |
| A2 | **subagent 是业务的基本执行单位** | 一个业务可声明/构建多个原生 subagent（同步 `SubAgent` / `CompiledSubAgent` 或后台 `AsyncSubAgent`）；需要多步或批量并发时在业务自己的 subagent / LangGraph graph 内实现。 | `subagents/business.py:Business.subagents/async_subagents` |
| A3 | **业务的执行依据是它自己的 tool / MCP 声明** | 业务只声明 subagent 参数与工具；MCP 服务端独立于业务类，需要 MCP 工具集的 subagent 在自身包装内用 `MCPAdapter` 作为客户端获取工具，不泄漏给 Supervisor 或其他业务。 | `Business.tools/model/system_prompt/...` 属性 |
| A4 | **workflow 不是独立业务属性，只是 subagent 的实现方式** | 确定性 DAG 用 `CompiledSubAgent`（`runnable` 为本地 LangGraph graph）或 `protocol_server/servers/` 中业务自有的异步 graph handler 包装；对话式能力用原生 `SubAgent`。业务只声明/返回 subagent 数组，不单独声明"工作流"。 | `subagents/business.py:Business.create_subagents` |
| A5 | **业务自带 prompt 与 skills** | `agent.md`（业务 instructions）、`skills/*/SKILL.md` 等随业务目录走，文件系统即配置；长期记忆可使用 LangGraph Store，由业务自身决定。 | `subagents/business.py:Business` |

由此得到业务契约面（一个业务必须且只需回答这五个问题）：

```text
我是谁        → name / description
我能做什么    → subagents / async_subagents  (A1/A4：deepagents 原生 subagent 数组)
我怎么做      → tools 属性 / MCPAdapter 客户端包装  (A3：本地 tool + MCP)
我知道什么    → agent.md / skills/            (A5：文件即配置)
我需要什么服务 → Settings.resume.*（RESUME_* 环境变量）  (每业务的 MCP / DB / protocol endpoint)
```

创建 subagent 的接口抽象在 `Business` 基类，子类继承并按需覆写：

- `create_subagents(model, *, checkpointer=None)`：同步 subagent 创建入口，基类返回
  `Business.subagents`（deepagents 原生 `SubAgent`/`CompiledSubAgent` dict 数组）；需要
  运行时构图时子类覆写此方法。
- `create_async_subagents()`：异步 subagent 创建入口，基类原样返回
  `Business.async_subagents`（原生 deepagents `AsyncSubAgent`）；平台 `BusinessRegistry`
  在装配 Supervisor 时解析协议服务器 URL/鉴权头，业务类不感知协议服务。
- 子类也可以直接设置参数属性（`system_prompt`/`mode`/`tools`/`model`/`middleware`/`interrupt_on`/`skills`/`response_format`/`permissions`/`runnable`/`graph_id`/`url`/`headers`/`update_strategy`/`webhook`/`notify_parent`），再用 `self.subagent()` / `self.compiled_subagent()` / `self.async_subagent()` 基于这些属性组合任意多个 subagents。

## 2. 分层：平台内核 vs 业务

```mermaid
graph TD
  subgraph 入口层
    AGUI["agui.py / api.py<br/>(AG-UI + /agents + /healthz)"]
  end
  subgraph 平台内核
    SUP["Supervisor<br/>main_agent.create_main_graph"]
    DOM["同步 subagents 装配<br/>Business.create_subagents"]
    SPEC["业务契约层<br/>subagents/business.py + registry.py"]
  end
  subgraph 业务
    BIZ["subagents/&lt;biz&gt;/business.py<br/>Business subclass (subagents / tools / skills / MCP client)"]
  end
  subgraph 服务编排
    PROTO["Agent Protocol server<br/>(每业务独立进程)"]
    MCPSVC["业务 MCP 服务 (每业务一实例)"]
    DB[("PostgreSQL<br/>agent_platform + &lt;biz&gt; 业务库")]
  end
  AGUI --> SUP --> DOM
  SPEC --> SUP
  BIZ --> SPEC
  SPEC --> PROTO --> BIZ
  DOM --> BIZ
  BIZ --> MCPSVC --> DB
  PROTO --> DB
```

依赖方向是单向的：**平台内核可以 import 业务，业务只能 import 平台的稳定契约**
（`business`）。业务不 import 任何协议服务代码，协议传输由 `registry.py` 在装配期注入。
业务之间永不互相 import；跨业务协作只能经 Supervisor 的 subagent 委派边界。
这是多业务能横向扩展的前提——加第 N 个业务不改动前 N-1 个业务的代码。

## 3. 执行模式与异步承载

### 3.1 subagent 数组（A1/A4）

业务直接构造 deepagents 原生 subagent 数组，不再维护平台自有的 spec/派生表：

- 同步：`subagents = [research_subagent, ...]`，元素为原生 `SubAgent` dict 或
  `CompiledSubAgent` dict（`{"name", "description", "runnable"}`）；需要运行时
  `model`/`checkpointer` 构图时覆写 `Business.create_subagents(model, checkpointer)`。
- 异步：`async_subagents = [AsyncSubAgent(...), ...]`，原生字段 `name`/`description`/
  `graph_id`/`url`/`headers`/`mode`/`update_strategy`/`webhook`/`notify_parent` 直传；
  `Business.create_async_subagents()` 只返回声明，`BusinessRegistry` 装配时注入协议
  endpoint（显式 `url` 优先，`""` 强制 ASGI；`headers` 合并鉴权头）。
- 一个业务不能同时声明同步与异步数组；`Business.validate()` 校验互斥、名称唯一与
  `<biz>.<workflow>` 命名空间。

### 3.2 同步 / 异步注册模式

业务注册形态由声明的数组决定：同步 `subagents` 注册为本地 subagent；异步
`async_subagents` 只注册为后台 `AsyncSubAgent`，不再创建该业务的同步 subagent；
两者混用会在 `Business.validate()` 报错。

协议传输完全在平台装配层完成，业务与协议服务解耦：

- `Business` 只声明原生 `AsyncSubAgent`，`create_async_subagents()` 原样返回；
- `BusinessRegistry.aggregate_async_subagents()` 在装配 Supervisor 时解析协议 endpoint
  `RESUME_PROTOCOL_URL > AGENT_PROTOCOL_URL` 并合并 `PROTOCOL_API_KEY`
  鉴权头（显式 `url` 优先，`""` 强制 ASGI；显式 `headers` 合并覆盖默认头）；
- 协议服务器处理器在 `protocol_server/servers/` 中由各业务独立定义/登记，并通过各自模块入口以独立进程部署。

### 3.3 命名空间与多业务共存

`graph_id` 强制 `<biz>.<workflow>`，由 `Business.validate()` 在装配期校验：


- 同步业务 `subagents` 数组由 `create_subagents()` 返回并经全体业务名称查重；
- 异步业务的 `async_subagents` 声明的 graph_id 在装配期校验命名空间与唯一性；对应的
  协议服务器处理器在 `protocol_server/servers/` 中按业务独立定义、独立进程部署。

违反即装配期报错，而不是运行期 `Unknown assistant`。

## 4. 多业务编排

### 4.1 装配期（一个进程内）

```text
ENABLED_SUBAGENTS ──▶ BusinessRegistry.assemble_supervisor(settings, model, ...)
                          │  （工厂实例化 BUSINESS_CLASSES 中的业务）
                          ├─ business.validate()          同步/异步互斥 + 名称唯一 + 命名空间
                          ├─ 同步业务 → aggregate_sync_subagents
                          │             → business.create_subagents() 聚合
                          ├─ 异步业务 → aggregate_async_subagents
                          │             → business.create_async_subagents() 聚合
                          │             → 平台解析协议 URL/headers
                          └─ 全局名称查重 → subagents 列表
                                    ▼
                       create_main_graph() 仅组装 Supervisor(deepagents)
```

Supervisor 按业务模式只看到一种注册入口：同步业务的本地 subagent，或异步业务的 AsyncSubAgent。业务内所有 subagent 名仍参与全局查重，因此加业务不会改变既有业务的委派语义。

### 4.2 服务编排（跨进程）

一个业务最多三类服务，全部按 `<BIZ>_` 前缀自描述，Compose 里就是可复制的服务块：

| 服务 | 键 | 说明 |
|------|----|------|
| 业务 MCP | `RESUME_MCP_URL` / `RESUME_MCP_HOST` / `RESUME_MCP_PORT`（`settings.resume.*`） | 每业务一个独立 FastMCP 实例，LiteLLM 按 `<biz>` 路由上游 |
| 业务库 | `RESUME_DATABASE_URL`（`settings.resume.database_url`） | 业务独占逻辑库，只有本业务的 MCP server 读写 |
| 协议服务器 | `RESUME_PROTOCOL_URL`（或 `AGENT_PROTOCOL_URL`） | 承载该业务 background subagent 的运行；每业务一个独立协议服务器进程（模块入口如 `protocol_server.servers.resume_pdf_parse`，绑定 `RESUME_PROTOCOL_SERVER_HOST/PORT`） |

平台侧不再存在任何单业务专属默认值：每个业务协议服务器由独立模块入口启动，`resume_mcp_url`、`resume_protocol_url` 这类字段均在业务命名空间。

### 4.3 新增一个业务（目标：只碰业务目录 + 一处注册）

1. `subagents/talent/`：`agent.md` + `skills/` +（可选 `subagents/*/agent.md`）
2. `business.py`：继承 `Business` 的业务类，声明 `name/description` 与
   `subagents`/`async_subagents`（或参数属性）；异步业务只声明 `AsyncSubAgent` 数组，
   不创建协议服务；MCP 服务端代码独立于业务类，业务只作为客户端在 subagent 包装内按需 `MCPAdapter`
3. `registry.BUSINESS_CLASSES += (TalentBusiness,)` 注册（工厂自动实例化，无 manifest）
4. 部署：复制 `talent-mcp` 服务块 + `resume-agent-server` 服务块改命令模块/服务名/端口，
   LiteLLM 增 `mcp_servers.talent`，`.env` 增 `TALENT_*`
5. 平台内核零改动（若第 5 步需要改平台代码，说明模型被违反，应先修模型）

## 5. 目录架构

### 5.1 现状（已按 A1–A5 收敛的部分）

```text
src/compony_agents/
├── main_agent.py           # Supervisor 组装（模型/资源 + Registry 聚合结果）
├── subagents/              # 业务契约层 + 业务目录（⚠ 命名遗留，见 5.2）
│   ├── business.py         #   Business 基类 + 原生 subagent 数组 + create/validate 接口
│   ├── registry.py         #   BusinessRegistry 工厂：实例化/筛选/校验/聚合 subagents + 协议传输解析
│   └── resume/             #   一个业务 = 一个自包含目录
│       ├── business.py     #     ResumeSyncBusiness / ResumeAsyncBusiness 示例（默认登记异步）
│       ├── agent.md        #     业务 instructions（A5）
│       ├── skills/         #     业务 skills（A5）
│       ├── parser.py/models.py/validation.py/pdf_parser/  # 业务实现细节
│       └── mcp/            #     业务自己的 MCP server（A3）
├── protocol_server/        # 自托管 Agent Protocol 服务（公共接口/框架 + 每业务独立进程）
│   ├── interface.py/server.py  # 公共接口与通用端点
│   └── servers/            #   每业务独立 server 模块（入口 + 按 graph_id 登记）
├── settings.py             # 分类显式配置（Settings 平台字段 + ResumeSettings，含默认值/注释）
├── persistence.py          # 共享 PostgreSQL 资源
└── api.py / agui.py        # 入口
```

### 5.2 目标布局与迁移顺序

现状有两处概念错位，它们会随业务数量放大成真实障碍，因此按下述顺序处理（不是一次性大爆炸重命名）：

```text
目标（P2/P3）                                  现位置
──────────────────────────────────────────────────────────────
platform/                                      main_agent.py + subagents/{business,registry}.py
├── supervisor/    入口与 Supervisor 装配        main_agent.py, api.py, agui.py
├── contract/      业务契约（A1/A4 + 注册）       business.py, registry.py
├── assembly/      同步/异步装配与聚合             BusinessRegistry
├── protocol/      协议服务器（每 graph 独立服务定义） protocol_server/
└── runtime/       进程级资源                     settings.py, persistence.py
businesses/<biz>/  业务目录（与平台同名域解耦）      subagents/<biz>/
```

迁移顺序与理由：

1. **P1 先立契约，不动目录**：`business.py` + `registry.py` + 装配期校验落地，把 A1/A4 变成
   可执行约束。目录改名会污染 review 与 git 历史，先把语义钉死。
2. **P2 改名 `subagents/` → `businesses/`**：这是当前最伤认知成本的一处——目录叫
   `subagents`，装进去的却是"业务"，而 `subagent` 在本模型里是业务内部的执行单位。
   `git mv` 一次完成，平台 import 全量替换；`subagents/registry.py` 升入 `contract/`。
3. **P3 协议服务保持独立目录 `protocol_server/`**：每个业务的服务器定义/进程入口位于
   `protocol_server/servers/`，业务类不 import 其中的任何代码。
4. 顶层 `platform/` 聚合为可选收尾：只有在平台代码继续膨胀时才做，否则维持
   `subagents/` + `protocol_server/` 的扁平结构即可，避免无收益的深度。

## 6. 验收口径

每一轮迭代必须同时满足：

- `ruff check` + `ruff format --check` 干净；
- `pytest` 全绿，且**新约束有回归测试**（校验类改动必须有一条能触发报错的测试，
  否则等于没有约束）；
- 契约测试：`Business.subagents` / `async_subagents` ↔ `create_*()` 一致，且每个 async
  subagent 的 graph_id 在 `protocol_server/servers/` 中有独立服务器定义与进程入口；
- 多业务演练：至少一条测试以"两个业务共存"为前提（namespaced graph_id、独立 endpoint、
  名字冲突即报错），因为单业务永远测不出编排缺陷；
- 文档与部署同步：`compose.yaml`、`.env.example`、`docs/*` 与代码同源，废弃项标注替代项。
