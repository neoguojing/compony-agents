# Agent memory

Place per-domain `AGENTS.md` files under `AGENT_MEMORY_DIR/<domain>/`. They are loaded as
DeepAgents memory context. Local memory data defaults to `.agent-memory/` and is ignored by Git;
Docker Compose mounts a named volume at the configured location. For production, connect the
LangGraph checkpointer to an access-controlled, durable backend and apply your organization's
retention and data-classification policies.
