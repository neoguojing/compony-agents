"""Tool-call limit middleware that guards agents against runaway tool loops.

Weak local models can hammer a tool (for example, ``start_async_task`` 58x
or ``resume_mcp`` search in a loop) despite textual "do not retry" guidance.
``ToolCallLimitMiddleware`` enforces hard caps the model cannot ignore; the
default ``continue`` behaviour feeds an error back to the model and lets it
recover rather than crashing the run.
"""

from typing import Any

from langchain.agents.middleware import ToolCallLimitMiddleware


def build_tool_call_limits(
    *,
    thread_limit: int,
    run_limit: int,
    per_tool_run_limits: dict[str, int] | None = None,
) -> list[ToolCallLimitMiddleware]:
    """Return limit middleware: one global cap plus optional per-tool caps.

    ``thread_limit``/``run_limit`` of ``0`` disables that specific dimension.
    """
    limits: list[ToolCallLimitMiddleware] = [
        ToolCallLimitMiddleware(
            thread_limit=thread_limit or None,
            run_limit=run_limit or None,
        )
    ]
    for tool_name, tool_run_limit in (per_tool_run_limits or {}).items():
        if tool_run_limit:
            limits.append(ToolCallLimitMiddleware(tool_name=tool_name, run_limit=tool_run_limit))
    return limits


def _int(settings: Any, name: str, default: int) -> int:
    return int(getattr(settings, name, default))


def domain_agent_limits(
    settings: Any,
    per_tool_run_limits: dict[str, int] | None = None,
) -> list[Any]:
    """Limits for a domain (sub)agent, incl. per-tool caps (e.g. its MCP proxy)."""
    return build_tool_call_limits(
        thread_limit=_int(settings, "subagent_tool_thread_limit", 20),
        run_limit=_int(settings, "subagent_tool_run_limit", 10),
        per_tool_run_limits=per_tool_run_limits,
    )


def supervisor_limits(settings: Any) -> list[Any]:
    """Limits for the supervisor: overall plus the queue/delegation tools."""
    return build_tool_call_limits(
        thread_limit=_int(settings, "subagent_tool_thread_limit", 20),
        run_limit=_int(settings, "subagent_tool_run_limit", 10),
        per_tool_run_limits={
            "start_async_task": _int(settings, "start_async_task_run_limit", 3),
            "task": _int(settings, "task_delegate_run_limit", 5),
        },
    )
