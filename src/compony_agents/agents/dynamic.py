"""Bounded map-reduce subagents for work that benefits from parallel fan-out."""

import asyncio
import inspect
import json
import operator
from collections.abc import Callable
from typing import Annotated, Any, NotRequired, TypedDict

from deepagents import CompiledSubAgent
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from langgraph.graph import END, START, StateGraph
from langgraph.types import Checkpointer, Send


class DynamicBatchState(TypedDict):
    items: list[Any]
    results: Annotated[list[dict[str, Any]], operator.add]
    item: NotRequired[Any]


def create_send_fanout_subagent(
    *,
    name: str,
    description: str,
    processor: Callable[[Any], Any],
    max_concurrency: int = 4,
    max_items: int = 100,
    checkpointer: Checkpointer | None = None,
) -> CompiledSubAgent:
    """Build a custom bounded LangGraph Send fan-out subagent with per-item outcomes."""
    if max_concurrency < 1:
        raise ValueError("max_concurrency must be at least 1.")
    if max_items < 1:
        raise ValueError("max_items must be at least 1.")

    semaphore = asyncio.Semaphore(max_concurrency)

    def dispatch(state: DynamicBatchState) -> list[Send]:
        items = state["items"]
        if len(items) > max_items:
            raise ValueError(f"A maximum of {max_items} items can be processed per request.")
        return [Send("process_item", {"item": item}) for item in items]

    async def process_item(state: DynamicBatchState) -> dict[str, Any]:
        item = state["item"]
        async with semaphore:
            try:
                if inspect.iscoroutinefunction(processor):
                    result = await processor(item)
                else:
                    result = await asyncio.to_thread(processor, item)
                    if inspect.isawaitable(result):
                        result = await result
            except Exception as error:
                return {
                    "results": [
                        {
                            "item": item,
                            "status": "failed",
                            "error": f"{type(error).__name__}: {error}",
                        }
                    ]
                }
        return {"results": [{"item": item, "status": "succeeded", "result": result}]}

    graph_builder = StateGraph(DynamicBatchState)
    graph_builder.add_node("process_item", process_item)
    graph_builder.add_conditional_edges(START, dispatch, ["process_item"])
    graph_builder.add_edge("process_item", END)
    graph = graph_builder.compile(checkpointer=checkpointer)

    async def run(state: dict[str, Any], config: dict[str, Any] | None = None) -> dict[str, Any]:
        messages = state.get("messages", [])
        if not messages:
            raise ValueError(f"{name} requires a JSON list in its task message.")
        content = getattr(messages[-1], "content", None)
        if content is None and isinstance(messages[-1], dict):
            content = messages[-1].get("content")
        if not isinstance(content, str):
            raise ValueError(f"{name} requires a JSON list in its task message.")
        try:
            items = json.loads(content)
        except json.JSONDecodeError as error:
            raise ValueError("Dynamic subagent input must be valid JSON.") from error
        if not isinstance(items, list):
            raise ValueError("Dynamic subagent input must be a JSON array.")
        runnable_config = {**(config or {}), "max_concurrency": max_concurrency}
        result = await graph.ainvoke(
            {"items": items, "results": []},
            config=runnable_config,
        )
        return {
            "messages": [
                AIMessage(content=json.dumps(result["results"], ensure_ascii=False, default=str))
            ]
        }

    def reject_sync_invocation(_state: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError(f"The {name} subagent must be invoked asynchronously.")

    return {
        "name": name,
        "description": description,
        "runnable": RunnableLambda(func=reject_sync_invocation, afunc=run),
    }
