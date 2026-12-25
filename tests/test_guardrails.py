from types import SimpleNamespace

from langchain.agents.middleware import ToolCallLimitMiddleware

from compony_agents.agents.guardrails import (
    build_tool_call_limits,
    domain_agent_limits,
    supervisor_limits,
)


def test_build_tool_call_limits_global_and_per_tool() -> None:
    limits = build_tool_call_limits(
        thread_limit=20,
        run_limit=10,
        per_tool_run_limits={"submit_background_task": 3, "task": 5},
    )
    assert len(limits) == 3
    assert all(isinstance(m, ToolCallLimitMiddleware) for m in limits)
    global_limit = limits[0]
    assert global_limit.tool_name is None
    assert global_limit.thread_limit == 20
    assert global_limit.run_limit == 10
    assert limits[1].tool_name == "submit_background_task"
    assert limits[1].run_limit == 3
    assert limits[2].tool_name == "task"
    assert limits[2].run_limit == 5


def test_build_tool_call_limits_zero_disables_dimension() -> None:
    (only_global,) = build_tool_call_limits(thread_limit=0, run_limit=8)
    assert only_global.thread_limit is None
    assert only_global.run_limit == 8
    # A zero per-tool cap drops that tool's limiter entirely.
    dropped = build_tool_call_limits(thread_limit=5, run_limit=5, per_tool_run_limits={"x": 0})
    assert len(dropped) == 1


def test_domain_agent_limits_use_settings() -> None:
    settings = SimpleNamespace(subagent_tool_thread_limit=15, subagent_tool_run_limit=7)
    limits = domain_agent_limits(settings)
    assert len(limits) == 1
    assert limits[0].thread_limit == 15
    assert limits[0].run_limit == 7


def test_supervisor_limits_add_queue_and_delegate_caps() -> None:
    settings = SimpleNamespace(
        subagent_tool_thread_limit=20,
        subagent_tool_run_limit=10,
        submit_background_task_run_limit=2,
        task_delegate_run_limit=4,
    )
    limits = supervisor_limits(settings)
    by_tool = {m.tool_name: m for m in limits}
    assert by_tool[None].run_limit == 10
    assert by_tool["submit_background_task"].run_limit == 2
    assert by_tool["task"].run_limit == 4


def test_limits_fall_back_to_defaults_when_settings_missing_fields() -> None:
    # SimpleNamespace without any limit attributes must not raise.
    settings = SimpleNamespace()
    assert [m.run_limit for m in domain_agent_limits(settings)] == [10]
