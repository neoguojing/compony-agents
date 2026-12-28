"""Middleware for the main Supervisor agent."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from langchain.agents.middleware import (
    AgentMiddleware,
    AgentState,
    ModelRequest,
    ModelResponse,
)
from langgraph.runtime import Runtime


def _content_text(content: Any, max_chars: int | None = None) -> str:
    if isinstance(content, str):
        text = content
    else:
        text = json.dumps(content, ensure_ascii=False, default=str)
    if max_chars is not None and len(text) > max_chars:
        return f"{text[:max_chars]}... ({len(text) - max_chars} chars truncated)"
    return text


def _format_message(message: Any, max_chars: int | None = None) -> str:
    role = (
        getattr(message, "type", None) or getattr(message, "role", None) or type(message).__name__
    )
    content = getattr(message, "content", message)
    lines = [f"[{role}]\n{_content_text(content, max_chars)}"]
    tool_calls = getattr(message, "tool_calls", None)
    if tool_calls:
        lines.append(f"tool_calls: {json.dumps(tool_calls, ensure_ascii=False, default=str)}")
    return "\n".join(lines)


def _tool_names(tools: Sequence[Any]) -> list[str]:
    names: list[str] = []
    for tool in tools:
        if isinstance(tool, dict):
            name = tool.get("name") or (tool.get("function") or {}).get("name")
        else:
            name = getattr(tool, "name", None)
        if name:
            names.append(str(name))
    return names


class LoggingMiddleware(AgentMiddleware):
    """Print main-agent prompts and model responses to stdout for debugging.

    ``wrap_model_call`` / ``awrap_model_call`` log the exact model request
    (system prompt, messages, tool names) right before the model invocation;
    ``before_model`` / ``after_model`` (and their async variants) log the graph
    state before and after the model node.
    """

    def __init__(self, *, max_content_chars: int | None = None) -> None:
        self.max_content_chars = max_content_chars

    @staticmethod
    def _emit(message: str) -> None:
        print(message, flush=True)

    def _format_messages(self, messages: Sequence[Any]) -> str:
        if not messages:
            return "(empty)"
        return "\n\n".join(_format_message(message, self.max_content_chars) for message in messages)

    def _log_state(self, stage: str, state: AgentState) -> None:
        messages = state.get("messages", [])
        self._emit(f"[main-agent] {stage}: about to call model with {len(messages)} messages")
        self._emit(self._format_messages(messages))

    def _log_model_request(self, stage: str, request: ModelRequest) -> None:
        parts = [f"[main-agent] {stage}: prompt sent to model"]
        if request.system_message is not None:
            parts.append(
                "[system]\n" + _content_text(request.system_message.content, self.max_content_chars)
            )
        else:
            parts.append("[system]\n(none)")
        parts.append(
            f"[messages] ({len(request.messages)})\n{self._format_messages([request.messages[-1]])}"
        )
        # tools = _tool_names(request.tools)
        # if tools:
        #     parts.append(f"[tools] ({len(tools)}) {', '.join(tools)}")
        self._emit("\n\n".join(parts))

    def _log_response(self, stage: str, state: AgentState) -> None:
        messages = state.get("messages", [])
        if not messages:
            self._emit(f"[main-agent] {stage}: model returned no messages")
            return
        self._emit(f"[main-agent] {stage}: model returned")
        self._emit(_format_message(messages[-1], self.max_content_chars))

    def before_model(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        self._log_state("before_model", state)
        return None

    async def abefore_model(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        self._log_state("abefore_model", state)
        return None

    def after_model(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        self._log_response("after_model", state)
        return None

    async def aafter_model(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        self._log_response("aafter_model", state)
        return None

    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> Any:
        self._log_model_request("wrap_model_call", request)
        return handler(request)

    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], Awaitable[ModelResponse]],
    ) -> Any:
        self._log_model_request("awrap_model_call", request)
        return await handler(request)
