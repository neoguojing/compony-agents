# 业务模型与系统架构

本文定义平台承载"业务"的模型，以及由此推导出的分层、目录结构和多业务编排规则。
它是评审口径：任何新增业务、任何平台改动，都应当能在这张模型里找到自己的位置；
找不到位置的设计即为越界。

## 1. 业务模型：五条公理

| # | 公理 | 含义 | 代码落点 |
|---|------|------|----------|
| A1 | **业务的承载与执行单位是 subagent** | 一个业务整体选择同步或异步注册，不把同一业务能力同时暴露为两种入口。同步 subagent 通过领域 Agent 委派；异步 subagent 由 carrier 后台执行。平台不认识"业务函数"、"业务接口"这类东西。 | `subagents/<biz>/business.py:SUBAGENTS` |
| A2 | **subagent 支持 dynamic 多并发** | 一个 subagent 可以是 map-reduce 形态：一份输入列表 → N 个并发执行 → 逐项结果，并发度与上限由声明控制。 | `agents/dynamic.py:create_send_fanout_subagent` |
| A3 | **业务的执行依据是它自己的 tool / MCP 声明** | 业务自带本地工具与 MCP 服务声明（allowlist + 连接）；同步业务的工具只注入本领域 Agent，异步业务由 handler 执行图访问其依赖，不泄漏给 Supervisor 或其他业务。 | `business.py:tools()/mcp_connection()/MCP_TOOLS` |
| A4 | **workflow 不是业务属性，只是 subagent 的一种执行方式** | 复杂业务需要 DAG 才能完成一次工作时，那个 subagent 用 `mode="workflow"`；简单业务用 `mode="agent"`；批量并发用 `mode="dynamic"`。业务只声明 subagent，不声明"工作流"。 | `subagents/spec.py:ExecutionMode` |
| A5 | **业务自带记忆与 skills** | `agent.md`（领域 instructions）、`subagents/*/agent.md`（prompt-only 子 Agent）、`skills/*/SKILL.md`、`<memory>/<biz>/AGENTS.md` 全部随业务目录走，文件系统即配置。 | `agents/registry.py:discover_agents` |

由此得到业务契约面（一个业务必须且只需回答这五个问题）：

```text
我是谁        → NAME / DESCRIPTION
我能做什么    → SUBAGENTS[]        (A1/A4：每个 subagent 声明 mode + background)
我怎么做      → tools()/mcp_connection()  (A3：本地 tool + MCP allowlist)
我知道什么    → agent.md / skills/ / memory   (A5：文件即配置)
我需要什么服务 → <BIZ>_<KEY> env 命名空间      (每业务的 MCP / DB / carrier endpoint)
```

## 2. 分层：平台内核 vs 业务

```mermaid
graph TD
  subgraph 入口层
    AGUI["agui.py / api.py<br/>(AG-UI + /agents + /healthz)"]
  end
  subgraph 平台内核
    SUP["Supervisor<br/>main_agent.create_main_graph"]
    DOM["Domain Agent 装配<br/>agents/runtime.py"]
    SPEC["业务契约层<br/>subagents/spec.py + registry.py"]
    CAR["异步承载抽象<br/>subagents/backends.py"]
  end
  subgraph 业务
    BIZ["businesses/&lt;biz&gt;/business.py<br/>SUBAGENTS / tools / mcp / skills / memory"]
  end
  subgraph 服务编排
    PROTO["carrier: Agent Protocol server<br/>(一种实现)"]
    MCPSVC["业务 MCP 服务 (每业务一实例)"]
    DB[("PostgreSQL<br/>agent_platform + &lt;biz&gt; 业务库")]
  end
  AGUI --> SUP --> DOM
  SPEC --> SUP
  BIZ --> SPEC
  SPEC --> CAR
  CAR --> PROTO --> BIZ
  DOM --> BIZ
  BIZ --> MCPSVC --> DB
  PROTO --> DB
```

依赖方向是单向的：**平台内核可以 import 业务，业务只能 import 平台的稳定契约**
（`spec`、`subagents/backends`、`agents/dynamic`、`agents/mcp`、`agents/memory`）。
业务之间永不互相 import；跨业务协作只能经 Supervisor 的 subagent 委派边界。
这是多业务能横向扩展的前提——加第 N 个业务不改动前 N-1 个业务的代码。

## 3. 执行模式与异步承载

### 3.1 mode：subagent 怎么跑（A4）

| mode | 由谁构建 | 形态 | 典型场景 |
|------|----------|------|----------|
| `agent` | 平台（从 `subagents/<name>/agent.md` 发现） | LLM 子 Agent | 需要判断、无需确定步骤 |
| `workflow` | 业务 `workflow_subagents()` | 编译好的 LangGraph DAG | 解析/校验/入库这类需确定性与守卫节点的复杂流程 |
| `dynamic` | 业务用平台 `create_send_fanout_subagent` | 有界 Send 扇出（map-reduce） | 批量处理，逐项成功/失败 |

`WORKFLOW_SUBAGENTS`（`graph_id → subagent 名`）与 `ASYNC_ASSISTANTS` 不再是业务手写
的两张表，而是从 `SUBAGENTS` **派生**的视图（`spec.workflow_map` / `spec.async_assistants`）。
手写两张表是单业务时代的债：业务一多，声明与实际构建的图必然漂移，且漂移是静默的。

### 3.2 background + backend：谁来跑异步任务

`background` 同时标记业务注册形态：一个业务的所有声明必须一致。`False` 表示注册为同步领域 Agent；`True` 表示只注册为异步 AsyncSubAgent，不再创建该业务的同步领域 Agent。混用会在装配校验时报错。异步模式下，
`subagents/backends.py` 的 backend 负责选择承载者：

```python
class AsyncBackend(Protocol):
    name: str

    def resolve(self, module, spec, settings) -> AsyncSubAgent | None: ...
```

- 默认实现 `agent_protocol`：自托管 Agent Protocol server（现 `protocol_server/`），
  endpoint 按业务解析 `<BIZ>_PROTOCOL_URL > PROTOCOL_SHARED_URL > AGENT_PROTOCOL_URL`。
- 该层为将来留的接缝：LangGraph Platform/Deploy、消息队列 worker、第三方托管运行环境，
  都只是一个新的 backend 名 + 一个 resolver，业务侧最多加 `backend="..."`。
- 业务不再知道 protocol server 的存在：`business.async_subagents()` 退化为对平台
  `build_async_subagents(module, settings)` 的一行委托（A1/A3 的"业务只描述自己"）。

### 3.3 命名空间与多业务共存

`graph_id` 强制 `<biz>.<workflow>`，由 `spec.validate_specs` 在装配期校验，同时校验
声明与实现一致：

- 同步业务的 `workflow_subagents()` 产出的名字必须等于声明的同步 `workflow`/`dynamic` 集合；
- 异步业务的 `task_handlers()` 产出的 handler 必须等于声明的异步 graph_id 集合。

违反即装配期报错，而不是运行期 `Unknown assistant`。多业务共用一个 protocol server
实例时，`assistant_id` 冲突在合并 registry 时报错。

## 4. 多业务编排

### 4.1 装配期（一个进程内）

```text
ENABLED_SUBAGENTS ──▶ registry.enabled_businesses(settings)
                          │
                          ├─ validate_business_services   每业务的 MCP/DB endpoint 就绪
                          ├─ spec.validate_specs          声明自洽 + 命名空间
                          ├─ 同步业务 → tools() + workflow_subagents()
                          │             → domain SubAgent + 嵌套 sync subagents
                          └─ 异步业务 → build_async_subagents()
                                        → AsyncSubAgent[]（含各自 backend/url）
                                    ▼
                       create_domain_subagents() → Supervisor(deepagents)
```

Supervisor 按业务模式只看到一种注册入口：同步业务的领域 Agent（含同步子图），或异步业务的 AsyncSubAgent。业务内所有 subagent 名仍参与全局查重，因此加业务不会改变既有业务的委派语义。

### 4.2 服务编排（跨进程）

一个业务最多三类服务，全部按 `<BIZ>_` 前缀自描述，Compose 里就是可复制的服务块：

| 服务 | 键 | 说明 |
|------|----|------|
| 业务 MCP | `<BIZ>_MCP_URL` / `<BIZ>_MCP_HOST` / `<BIZ>_MCP_PORT` | 每业务一个独立 FastMCP 实例，LiteLLM 按 `<biz>` 路由上游 |
| 业务库 | `<BIZ>_DATABASE_URL` | 业务独占逻辑库，只有本业务的 MCP server 读写 |
| 异步 carrier | `<BIZ>_PROTOCOL_URL`（或 `PROTOCOL_SHARED_URL`） | 承载该业务 background subagent 的运行；一实例可隔离单业务或多租户 |

平台侧不再存在任何单业务专属默认值：`PROTOCOL_BUSINESS`（单业务，已废弃，由
`PROTOCOL_BUSINESSES` 取代）、`AGUI_AGENT_DOMAIN`（可空，仅为同步业务设置优先偏好，
不启用业务，也不能选择异步-only 业务）、
`resume_mcp_url` 这类字段（已迁入业务命名空间）。

### 4.3 新增一个业务（目标：只碰业务目录 + 一处注册）

1. `businesses/talent/`：`agent.md` + `skills/` +（可选 `subagents/*/agent.md`）
2. `business.py`：`NAME/DESCRIPTION/SUBAGENTS` + `tools()/mcp_connection()` +
   （有 background 时）`task_handlers()` + （有 MCP 时）`build_mcp_server()`
3. `registry.BUSINESSES["talent"]` 注册（代码即注册，无 manifest）
4. 部署：复制 `talent-mcp` 服务块 + `agent-server` 块改 `PROTOCOL_BUSINESSES`，
   LiteLLM 增 `mcp_servers.talent`，`.env` 增 `TALENT_*`
5. 平台内核零改动（若第 5 步需要改平台代码，说明模型被违反，应先修模型）

## 5. 目录架构

### 5.1 现状（已按 A1–A5 收敛的部分）

```text
src/compony_agents/
├── agents/                 # 平台内核：Supervisor 装配、领域 Agent 装配、执行模式工具箱
│   ├── main_agent.py       #   Supervisor 组装 + 业务装配期校验
│   ├── runtime.py          #   领域 Agent：agent.md/skills/memory → create_deep_agent
│   ├── dynamic.py          #   A2：dynamic 多并发 subagent 构造器（平台提供，业务复用）
│   ├── registry.py         #   A5：文件系统发现 agent.md / subagents / skills
│   ├── mcp.py / memory.py  #   A3 / A5：MCP 代理工具、业务记忆工具
│   └── guardrails.py       #   工具调用上限（每业务 MCP 独立帽）
├── subagents/              # 业务契约层 + 业务目录（⚠ 命名遗留，见 5.2）
│   ├── spec.py             #   A1/A4：SubagentSpec + 派生视图 + 一致性校验
│   ├── backends.py         #   异步承载抽象（agent_protocol 为默认实现）
│   ├── registry.py         #   BUSINESSES 注册表 + 启用集合 + 服务就绪校验
│   └── resume/             #   一个业务 = 一个自包含目录
│       ├── business.py     #     契约面（唯一被平台读取的文件）
│       ├── agent.md        #     领域 instructions（A5）
│       ├── skills/         #     业务 skills（A5）
│       ├── config.py       #     <BIZ>_<KEY> 命名空间 + 业务内默认值
│       ├── agent.py        #     workflow/dynamic subagent 构建（A4）
│       ├── tasks.py        #     background subagent 的 handler（A1 异步侧）
│       ├── parser.py/models.py/validation.py/mcp_repository.py/pdf_parser/  # 业务实现细节
│       └── mcp/            #     业务自己的 MCP server（A3）
├── protocol_server/        # 一种异步承载实现（Agent Protocol）
├── settings.py             # 平台配置（业务专属值一律不进这里）
├── persistence.py          # 共享 PostgreSQL 资源
├── api.py / agui.py        # 入口
└── config/memory/          # 业务记忆文件宿主目录
```

### 5.2 目标布局与迁移顺序

现状有两处概念错位，它们会随业务数量放大成真实障碍，因此按下述顺序处理（不是一次性大爆炸重命名）：

```text
目标（P2/P3）                                  现位置
──────────────────────────────────────────────────────────────
platform/                                      agents/ + subagents/{spec,registry,backends}.py
├── supervisor/    入口与 Supervisor 装配        main_agent.py, api.py, agui.py
├── contract/      业务契约（A1/A4 + 注册 + 承载） spec.py, registry.py, backends.py
├── assembly/      领域 Agent 装配与执行模式工具箱 runtime.py, dynamic.py, mcp.py, memory.py, agents/registry.py
├── carriers/      异步承载实现（可插拔）          protocol_server/ → carriers/agent_protocol/
└── runtime/       进程级资源                     settings.py, persistence.py
businesses/<biz>/  业务目录（与平台同名域解耦）      subagents/<biz>/
```

迁移顺序与理由：

1. **P1 先立契约，不动目录**：`spec.py` + `backends.py` + 装配期校验落地，把 A1/A4 变成
   可执行约束。目录改名会污染 review 与 git 历史，先把语义钉死。
2. **P2 改名 `subagents/` → `businesses/`**：这是当前最伤认知成本的一处——目录叫
   `subagents`，装进去的却是"业务"，而 `subagent` 在本模型里是业务内部的执行单位。
   `git mv` 一次完成，平台 import 全量替换；`subagents/registry.py` 升入 `contract/`。
3. **P3 `protocol_server/` → `carriers/agent_protocol/`**：用目录名固化"它只是一个实现"，
   避免出现第二个 backend 时它仍占据顶层。此时若已有第二个 backend，目录结构无需再变。
4. 顶层 `platform/` 聚合为可选收尾：只有在平台代码继续膨胀（出现 `carriers/` 之外更多
   实现）时才做，否则维持 `agents/` + `contract/` 的扁平结构即可，避免无收益的深度。

## 6. 验收口径

每一轮迭代必须同时满足：

- `ruff check` + `ruff format --check` 干净；
- `pytest` 全绿，且**新约束有回归测试**（校验类改动必须有一条能触发报错的测试，
  否则等于没有约束）；
- 契约测试：`SUBAGENTS` ↔ `workflow_subagents()` ↔ `task_handlers()` 三方一致；
- 多业务演练：至少一条测试以"两个业务共存"为前提（namespaced graph_id、独立 endpoint、
  名字冲突即报错），因为单业务永远测不出编排缺陷；
- 文档与部署同步：`compose.yaml`、`.env.example`、`docs/*` 与代码同源，废弃项标注替代项。
