"""Module-scoped long-term memory tools backed by the LangGraph store."""

import json

from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool, StructuredTool


def _namespace(module_id: str, runtime: ToolRuntime) -> tuple[str, str, str]:
    configurable = runtime.config.get("configurable", {})
    owner_id = configurable.get("user_id") or configurable.get("thread_id")
    if not isinstance(owner_id, str) or not owner_id:
        raise ValueError("A user_id or thread_id is required to scope persistent memory.")
    return ("agent-memory", module_id, owner_id)


def create_memory_tools(module_id: str) -> list[BaseTool]:
    """Create tools whose memory is isolated by business module and user/thread."""

    def remember_memory(key: str, content: str, runtime: ToolRuntime) -> str:
        """Store a concise, durable fact for this business module and user."""
        if not key.strip() or len(key) > 160:
            raise ValueError("Memory key must contain 1 to 160 characters.")
        if not content.strip() or len(content) > 8000:
            raise ValueError("Memory content must contain 1 to 8000 characters.")
        if runtime.store is None:
            raise RuntimeError("Persistent memory is unavailable for this agent invocation.")
        runtime.store.put(
            _namespace(module_id, runtime),
            key.strip(),
            {"content": content.strip()},
        )
        return "Memory saved."

    def recall_memory(query: str, runtime: ToolRuntime) -> str:
        """Search durable facts stored for this business module and user."""
        if not query.strip():
            raise ValueError("Memory search query must not be empty.")
        if runtime.store is None:
            raise RuntimeError("Persistent memory is unavailable for this agent invocation.")
        results = runtime.store.search(_namespace(module_id, runtime), query=query, limit=5)
        return json.dumps(
            [{"key": item.key, **item.value} for item in results],
            ensure_ascii=False,
            default=str,
        )

    return [
        StructuredTool.from_function(
            func=remember_memory,
            name=f"{module_id}_remember_memory",
            description=(
                "Save non-sensitive, reusable business context in this module's private "
                "PostgreSQL memory. Do not store credentials or unnecessary personal data."
            ),
        ),
        StructuredTool.from_function(
            func=recall_memory,
            name=f"{module_id}_recall_memory",
            description="Search this module's private long-term memory for relevant context.",
        ),
    ]
