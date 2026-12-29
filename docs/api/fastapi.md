# FastAPI 接口文档(自动生成)

> 本文与 `openapi.json` 由 `make api-docs` 从 `compony_agents.api:app` 导出,请勿手工编辑。
> 运行时交互文档见服务的 `/docs`(Swagger UI)端点;
> AG-UI 的 SSE 事件流不在 OpenAPI 中建模,说明见 [app.md](./app.md)。


服务:`Compony Agents` · 版本:`0.1.0`

## Endpoints

### POST `/agent`

Langgraph Agent Endpoint  
operationId: `langgraph_agent_endpoint_agent_post`

请求体 `application/json`（必填）:`[RunAgentInput](#data-models)`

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

### POST `/api/webhooks/agent-run`

Receive Agent Run Webhook  
Receive a completed background run and continue the main graph.

A business protocol server posts the terminal run result here (the URL comes
from the ``AsyncSubAgent.webhook`` registration). The callback is converted
into a user message on the parent conversation thread (``parent_thread_id``
when present, otherwise ``thread_id``) and passed to the shared compiled main
graph through ``ainvoke``.  
operationId: `receive_agent_run_webhook_api_webhooks_agent_run_post`

请求体 `application/json`（必填）:`[AgentRunWebhookPayload](#data-models)`

(字段定义见 Data Models 中的 [AgentRunWebhookPayload])

| 响应 | 模型 |
| --- | --- |
| 200 | Successful Response `application/json` → [AgentRunWebhookResponse](#data-models) |
| 422 | Validation Error `application/json` → [HTTPValidationError](#data-models) |

### POST `/files`

Upload File  
Store an uploaded file in the business's shared file directory.

The returned ``file_path`` is an absolute server-side path that can be passed to
the supervisor (``/agent``) or a business protocol server for background parsing.  
operationId: `upload_file_files_post`

请求体 `multipart/form-data`（必填）:`[Body_upload_file_files_post](#data-models)`

(字段定义见 Data Models 中的 [Body_upload_file_files_post])

| 响应 | 模型 |
| --- | --- |
| 200 | Successful Response `application/json` → [FileUploadResponse](#data-models) |
| 422 | Validation Error `application/json` → [HTTPValidationError](#data-models) |

### GET `/healthz`

Healthz  
operationId: `healthz_healthz_get`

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

### `AgentRunWebhookPayload`
Completion callback posted by a business protocol server.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `event` | string | null | 否 |  |
| `run_id` | string | null | 否 |  |
| `thread_id` | string | 是 | minLength=1 |
| `assistant_id` | string | null | 否 |  |
| `status` | string | 否 | default="success" |
| `result` | any | 否 |  |
| `error` | string | null | 否 |  |
| `parent_thread_id` | string | null | 否 |  |

### `AgentRunWebhookResponse`
Outcome of feeding a background run result into the main graph.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `status` | string | 是 |  |
| `thread_id` | string | 是 |  |
| `run_id` | string | null | 否 |  |
| `assistant_id` | string | null | 否 |  |
| `reply` | string | null | 否 |  |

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

### `Body_upload_file_files_post`

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `file` | string<binary> | 是 | File to store in the business file directory. |
| `business` | string | 否 | Business id whose file directory receives the file.; default="resume" |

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

### `FileUploadResponse`
Stored upload location for passing to a business subagent.

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `business` | string | 是 |  |
| `file_name` | string | 是 |  |
| `stored_file_name` | string | 是 |  |
| `file_path` | string | 是 |  |
| `size_bytes` | integer | 是 |  |
| `content_type` | string | null | 否 |  |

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
