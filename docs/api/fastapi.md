# FastAPI 接口文档(自动生成)

> 本文与 `openapi.json` 由 `make api-docs` 从 `compony_agents.api:app` 导出,请勿手工编辑。
> 运行时交互文档见服务的 `/docs`(Swagger UI)端点;
> AG-UI 的 SSE 事件流不在 OpenAPI 中建模,说明见 [app.md](./app.md)。


服务:`Compony Agents` · 版本:`0.1.0`

## Endpoints

### POST `/agent`

Langgraph Agent Endpoint  
operationId: `langgraph_agent_endpoint_agent_post`

请求体:`[RunAgentInput](#data-models)`

(字段定义见 Data Models 中的 [RunAgentInput])

| 响应 | 模型 |
| --- | --- |
| 200 | Successful Response `application/json` → any |
| 422 | Validation Error `application/json` → [HTTPValidationError](#data-models) |

### GET `/agent/health`

Health  
Health check.  
operationId: `health_agent_health_get`

| 响应 | 模型 |
| --- | --- |
| 200 | Successful Response `application/json` → any |

### GET `/agents`

List Agents  
operationId: `list_agents_agents_get`

| 响应 | 模型 |
| --- | --- |
| 200 | Successful Response `application/json` → object |

### GET `/healthz`

Healthz  
operationId: `healthz_healthz_get`

| 响应 | 模型 |
| --- | --- |
| 200 | Successful Response `application/json` → object |

### GET `/modules`

List Modules  
operationId: `list_modules_modules_get`

| 响应 | 模型 |
| --- | --- |
| 200 | Successful Response `application/json` → object |

## Data Models

### `ActivityMessage`
Structured progress that is not conversation content, materialised as a
message so it keeps its place in the sequence. Stands alone rather than
composing BaseMessage, because its content is an object rather than a
string.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `subagentRunId` | string | null | 否 |  |
| `id` | string | 是 |  |
| `role` | string | 否 | default="activity" |
| `activityType` | string | 是 |  |
| `content` | object | 是 |  |
| `metadata` | object | null | 否 |  |

### `AssistantMessage`
A message from the agent. Content is optional because a turn may consist
only of tool calls.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `subagentRunId` | string | null | 否 |  |
| `id` | string | 是 |  |
| `role` | string | 否 | default="assistant" |
| `name` | string | null | 否 |  |
| `encryptedValue` | string | null | 否 |  |
| `metadata` | object | null | 否 |  |
| `content` | string | null | 否 |  |
| `toolCalls` | array<[ToolCall](#data-models)> | null | 否 |  |

### `AudioPart`
An audio part.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `type` | string | 否 | default="audio" |
| `id` | string | null | 否 |  |
| `source` | any | 是 |  |
| `metadata` | any | null | 否 |  |

### `Context`
A named piece of ambient information given to the agent for the run,
distinct from the conversation.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `description` | string | 是 |  |
| `value` | string | 是 |  |

### `DataSource`
Bytes carried inline.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `type` | string | 否 | default="data" |
| `value` | string | 是 |  |
| `mimeType` | string | 是 |  |

### `DeveloperMessage`
Instructions from the application developer.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `subagentRunId` | string | null | 否 |  |
| `id` | string | 是 |  |
| `role` | string | 否 | default="developer" |
| `name` | string | null | 否 |  |
| `encryptedValue` | string | null | 否 |  |
| `metadata` | object | null | 否 |  |
| `content` | string | 是 |  |

### `DocumentPart`
A document part.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `type` | string | 否 | default="document" |
| `id` | string | null | 否 |  |
| `source` | any | 是 |  |
| `metadata` | any | null | 否 |  |

### `FileSource`
Bytes already at the provider, named by a handle the provider issued: an
OpenAI or Anthropic file id, a Gemini file URI, a storage URL only that
provider can read. No bytes travel and nothing is fetched. Only the
provider that minted the handle can resolve it; a peer that cannot drops
the part as it drops any part it cannot use.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `type` | string | 否 | default="file" |
| `value` | string | 是 |  |
| `provider` | string | null | 否 |  |
| `mimeType` | string | null | 否 |  |

### `FunctionCall`
The name and arguments of a tool call.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `name` | string | 是 |  |
| `arguments` | string | 是 |  |

### `HTTPValidationError`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `detail` | array<[ValidationError](#data-models)> | 否 |  |

### `ImagePart`
An image part.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `type` | string | 否 | default="image" |
| `id` | string | null | 否 |  |
| `source` | any | 是 |  |
| `metadata` | any | null | 否 |  |

### `ReasoningMessage`
A span of the agent's reasoning, materialised as a message. Stands alone
rather than composing BaseMessage, because it carries no name.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `subagentRunId` | string | null | 否 |  |
| `id` | string | 是 |  |
| `role` | string | 否 | default="reasoning" |
| `content` | string | 是 |  |
| `encryptedValue` | string | null | 否 |  |
| `metadata` | object | null | 否 |  |

### `ResumeEntry`
An answer to one interrupt, sent on the run that continues from it.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `interruptId` | string | 是 |  |
| `status` | string (resolved|cancelled) | 是 |  |
| `payload` | any | null | 否 |  |
| `metadata` | object | null | 否 |  |

### `RunAgentInput`
A request to run an agent. Also echoed back as RUN_STARTED.input. Only
threadId, runId and messages are required: those are the three the SDKs
already agree on, and for tools and context an absent key and an empty
array mean the same thing, so requiring them would catch nothing a
producer could get wrong.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `threadId` | string | 是 |  |
| `runId` | string | 是 |  |
| `protocolVersion` | string | null | 否 |  |
| `parentRunId` | string | null | 否 |  |
| `state` | any | null | 否 |  |
| `messages` | array<any> | 是 |  |
| `tools` | array<[Tool](#data-models)> | null | 否 |  |
| `context` | array<[Context](#data-models)> | null | 否 |  |
| `forwardedProps` | any | null | 否 |  |
| `resume` | array<[ResumeEntry](#data-models)> | null | 否 |  |

### `SystemMessage`
Instructions from the system.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `subagentRunId` | string | null | 否 |  |
| `id` | string | 是 |  |
| `role` | string | 否 | default="system" |
| `name` | string | null | 否 |  |
| `encryptedValue` | string | null | 否 |  |
| `metadata` | object | null | 否 |  |
| `content` | string | 是 |  |

### `TextPart`
A text part.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `type` | string | 否 | default="text" |
| `id` | string | null | 否 |  |
| `text` | string | 是 |  |
| `metadata` | any | null | 否 |  |

### `Tool`
A tool the agent may call.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `name` | string | 是 |  |
| `description` | string | 是 |  |
| `parameters` | any | null | 否 |  |
| `metadata` | object | null | 否 |  |

### `ToolCall`
A call an assistant message made. Carries no subagent attribution of its
own and inherits its containing message's, since several calls can share
one parent.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 |  |
| `type` | string | 否 | default="function" |
| `function` | [FunctionCall](#data-models) | 是 |  |
| `encryptedValue` | string | null | 否 |  |
| `metadata` | object | null | 否 |  |

### `ToolMessage`
What a tool returned, as a message in the conversation. Stands alone
rather than composing BaseMessage, because it carries no name.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `subagentRunId` | string | null | 否 |  |
| `id` | string | 是 |  |
| `role` | string | 否 | default="tool" |
| `content` | string | array<any> | 是 |  |
| `toolCallId` | string | 是 |  |
| `error` | string | null | 否 |  |
| `encryptedValue` | string | null | 否 |  |
| `metadata` | object | null | 否 |  |

### `UrlSource`
Bytes referenced by URL, fetched by whoever needs them.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `type` | string | 否 | default="url" |
| `value` | string | 是 |  |
| `mimeType` | string | null | 否 |  |

### `UserMessage`
A message from the person using the application.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `subagentRunId` | string | null | 否 |  |
| `id` | string | 是 |  |
| `role` | string | 否 | default="user" |
| `name` | string | null | 否 |  |
| `encryptedValue` | string | null | 否 |  |
| `metadata` | object | null | 否 |  |
| `content` | string | array<any> | 是 |  |

### `ValidationError`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `loc` | array<string | integer> | 是 |  |
| `msg` | string | 是 |  |
| `type` | string | 是 |  |
| `input` | any | 否 |  |
| `ctx` | object | 否 |  |

### `VideoPart`
A video part.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `type` | string | 否 | default="video" |
| `id` | string | null | 否 |  |
| `source` | any | 是 |  |
| `metadata` | any | null | 否 |  |
