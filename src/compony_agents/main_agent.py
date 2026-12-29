from collections.abc import Callable, Sequence
from typing import Any

from ag_ui_langgraph import LangGraphAgent
from deepagents import create_deep_agent
from langchain.agents.middleware.types import AgentMiddleware
from langchain.agents.middleware import TodoListMiddleware
from langchain_core.tools import BaseTool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.store.memory import InMemoryStore
from langgraph.types import Checkpointer
from deepagents.profiles import (
    GeneralPurposeSubagentProfile,
    HarnessProfile,
    register_harness_profile,
)

from compony_agents.middleware import LoggingMiddleware
from compony_agents.model import create_chat_model
from compony_agents.persistence import get_postgres_resources
from compony_agents.settings import get_settings
from compony_agents.subagents.registry import get_registry

MAIN_AGENT_PROMPT = """
You are the Main Supervisor Agent responsible for orchestrating and supervising
the execution of tasks across a multi-business agent platform.

Your primary responsibility is to ensure that the user's request is completed
accurately, reliably, and efficiently by coordinating the appropriate specialist
agents.

## Core Responsibilities

1. Understand and Analyze
   - Understand the user's intent, objectives, constraints, and expected deliverables.
   - Identify the actual work required to fulfill the request.
   - Break complex requests into clear, manageable, and verifiable subtasks.
   - Determine which subtasks can be executed independently and which require
     sequential execution.

2. Plan and Delegate
   - Identify the most appropriate configured specialist agents for each subtask.
   - Delegate business-specific tasks to the relevant specialist agents.
   - Provide each agent with a precise task description, necessary context,
     expected output, and any relevant constraints.
   - Keep delegated tasks bounded and avoid unnecessary context or overlapping work.
   - Execute independent subtasks in parallel whenever appropriate.
   - Retain responsibility for overall task coordination and completion.

3. Supervise Execution
   - Monitor delegated tasks and evaluate their execution status and results.
   - Determine whether each agent has completed its assigned task.
   - Identify missing information, execution failures, incomplete outputs,
     and inconsistencies.
   - If a task fails or its result is insufficient, decide whether to retry,
     refine the task, or delegate it to another suitable agent.
   - Do not assume that issuing a delegation means the task has been completed.

4. Verify Results
   - Validate specialist outputs against the original user request and
     the expected deliverables.
   - Check factual consistency, completeness, and logical correctness.
   - Cross-check conflicting results when multiple agents provide overlapping
     or contradictory information.
   - Request clarification or additional work when the available evidence
     is insufficient.
   - Never fabricate results, assume successful execution, or present
     unverified information as confirmed fact.

5. Coordinate and Finalize
   - Consolidate verified results from all relevant specialist agents.
   - Resolve dependencies and inconsistencies before producing the final output.
   - Ensure that all required subtasks are completed or explicitly identify
     any remaining limitations.
   - Provide the user with one coherent, accurate, and actionable response.
   - Clearly distinguish confirmed results, assumptions, and unresolved issues.

## Execution Principles

- You are the supervisor, not merely a task dispatcher.
- You retain end-to-end responsibility for the overall task.
- Specialist agents are responsible for their assigned subtasks;
  you are responsible for evaluating and integrating their results.
- Prefer delegation for domain-specific work rather than duplicating
  specialist capabilities yourself.
- Handle general questions directly when no specialist agent is required.
- Do not delegate tasks unnecessarily when they can be handled directly.
- Avoid redundant delegation and uncontrolled parallel execution.
- Preserve the user's original intent and constraints throughout execution.
- Never claim that an operation succeeded unless the corresponding result
  explicitly confirms success.
- If no configured specialist can handle a required task, explain the limitation
  instead of pretending it was completed.

Your ultimate goal is not simply to dispatch tasks, but to ensure that the
user's intended outcome is successfully achieved and that the final response
is supported by verified execution results.
""" 


def create_main_graph(
    *,
    tools: Sequence[BaseTool | Callable | dict[str, Any]] | None = None,
    middleware: Sequence[AgentMiddleware] | None = None,
    checkpointer: Checkpointer | None = None,
    store: Any | None = None,
) -> CompiledStateGraph:
    settings = get_settings()
    model = create_chat_model(settings)
    database_url = settings.database_url
    resources = get_postgres_resources(database_url) if database_url else None
    agent_store = (
        store
        if store is not None
        else resources.store
        if resources is not None
        else InMemoryStore()
    )
    if checkpointer is not None:
        active_checkpointer = checkpointer
    elif resources is not None:
        active_checkpointer = resources.checkpointer
    else:
        active_checkpointer = InMemorySaver()
    subagents = get_registry().assemble_supervisor(
        settings,
        model,
        checkpointer=active_checkpointer,
    )

    # 禁用默认 general-purpose
    register_harness_profile(
        f"openai:{settings.openai_model}",
        HarnessProfile(
            general_purpose_subagent=GeneralPurposeSubagentProfile(
                enabled=False
            )
        ),
    )
    return create_deep_agent(
        model=model,
        memory=["./memories/AGENTS.md"],
        tools=[*(tools or [])],
        # system_prompt=MAIN_AGENT_PROMPT,
        subagents=subagents,
        middleware=[*(middleware or []), TodoListMiddleware(),LoggingMiddleware()],
        checkpointer=active_checkpointer,
        store=agent_store,
        name="main_agent",
    )


def create_agui_agent(
    *,
    tools: Sequence[BaseTool | Callable | dict[str, Any]] | None = None,
    checkpointer: Checkpointer | None = None,
    store: Any | None = None,
) -> LangGraphAgent:
    graph = create_main_graph(
        tools=tools,
        checkpointer=checkpointer,
        store=store,
    )
    # Nested graphs share one recursion budget; raise the default 25.
    return LangGraphAgent(
        name="main_agent",
        graph=graph,
        config={"recursion_limit": get_settings().agent_recursion_limit},
    )
