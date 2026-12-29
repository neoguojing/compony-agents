# litellm 服务接口（模型网关 + MCP 代理）

来源：`config/litellm/config.yaml`。基础地址：本机 `http://localhost:${LITELLM_PORT:-4000}`；Compose 网络内 `http://litellm:4000`。

## 认证

所有调用带 `Authorization: Bearer <LITELLM_MASTER_KEY>`（`general_settings.master_key`）。app/各业务协议服务器与本机开发共用同一 key。

## 接口面

| 路径 | 协议 | 用途 |
| --- | --- | --- |
| `/v1/chat/completions` 等 | OpenAI 兼容 | Supervisor、业务 subagent 与 PDF workflow（app 与各业务协议服务器进程）的模型调用入口（`OPENAI_BASE_URL` 指向 `/v1`） |
| `/resume_mcp/mcp` | MCP Streamable HTTP | 代理到 `http://resume-mcp:8002/mcp`（`mcp_servers.resume_mcp`，每业务一条上游），app 与 resume-agent-server 经此访问简历工具 |
| `/health/liveliness` | HTTP | Compose healthcheck 使用 |

## 模型别名表（config.yaml 实际内容）

| 别名 (`model_name`) | 上游 | Provider 地址来源 |
| --- | --- | --- |
| `qwen-27b`（默认 `OPENAI_MODEL`） | `ollama/qwen3.8:27b` | `OLLAMA_API_BASE` |
| `qwen-latest` | `ollama/qwen3.8:latest` | `OLLAMA_API_BASE` |
| `gemma-12b` | `ollama/gemma4:12b-it-q8_0` | `OLLAMA_API_BASE` |
| `gemma-31b-cloud` | `ollama/gemma4:31b-cloud` | `OLLAMA_API_BASE` |
| `qwen-vl-4b` | `openai/qwen3-vl-4b` | `VLLM_API_BASE` + `VLLM_API_KEY` |
| `embedding-gemma` | `ollama/embeddinggemma:latest` | `OLLAMA_API_BASE` |
| `embedding-bge` | `ollama/bge-m3:latest` | `OLLAMA_API_BASE` |
| `openrouter-free` | `openrouter/google/gemma-4-31b-it:free` | OpenRouter + `OPENROUTER_API_KEY` |
| `gemini` | `gemini/gemma-4-31b-it` | `GEMINI_API_KEY` |
| `groq` | `groq/qwen/qwen3.8-27b` | `GROQ_API_KEY` |

注意：`OPENAI_API_KEY` 当前未被任何别名引用（预留）；`drop_params: true` 会静默丢弃上游不支持的参数；`set_verbose: true` 开启详细日志。容器访问宿主机 Ollama/vLLM 用 `host.docker.internal`，且 `NO_PROXY` 默认包含该地址（见 develop.md 代理变量说明）。
