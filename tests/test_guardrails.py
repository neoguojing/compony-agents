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
        per_tool_run_limits={"start_async_task": 3, "task": 5},
    )
    assert len(limits) == 3
    assert all(isinstance(m, ToolCallLimitMiddleware) for m in limits)
    global_limit = limits[0]
    assert global_limit.tool_name is None
    assert global_limit.thread_limit == 20
    assert global_limit.run_limit == 10
    assert limits[1].tool_name == "start_async_task"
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


def test_domain_agent_limits_accept_per_tool_caps() -> None:
    settings = SimpleNamespace(subagent_tool_thread_limit=20, subagent_tool_run_limit=10)
    limits = domain_agent_limits(settings, {"resume_mcp": 3})
    assert len(limits) == 2
    assert limits[1].tool_name == "resume_mcp"
    assert limits[1].run_limit == 3


def test_runtime_caps_mcp_proxy_tools_per_domain(monkeypatch) -> None:
    from pathlib import Path
    from types import SimpleNamespace as NS

    from compony_agents.agents import runtime

    captured: dict = {}
    definition = NS(
        domain="resume",
        directory=Path("/nonexistent"),
        instructions="x",
        description="d",
        subagents=(),
        skills=(),
    )
    mcp_tool = NS(name="resume_mcp")
    monkeypatch.setattr(
        runtime,
        "get_settings",
        lambda: NS(
            agent_config_dir=Path("/nonexistent"),
            agent_memory_dir=Path("/nonexistent"),
            litellm_master_key="k",
            openai_base_url="http://x",
            openai_model="m",
            model_disable_thinking=False,
            mcp_tool_run_limit=2,
            subagent_tool_thread_limit=20,
            subagent_tool_run_limit=10,
        ),
    )
    monkeypatch.setattr(runtime, "load_agent", lambda *_: definition)
    monkeypatch.setattr(runtime, "ChatOpenAI", lambda **_: "model")
    monkeypatch.setattr(
        runtime,
        "create_deep_agent",
        lambda **kwargs: captured.update(kwargs) or "graph",
    )

    runtime.create_domain_agent("resume", tools=[mcp_tool])

    limits = captured["middleware"]
    per_tool = [m for m in limits if getattr(m, "tool_name", None) == "resume_mcp"]
    assert per_tool and per_tool[0].run_limit == 2


def test_supervisor_limits_add_queue_and_delegate_caps() -> None:
    settings = SimpleNamespace(
        subagent_tool_thread_limit=20,
        subagent_tool_run_limit=10,
        start_async_task_run_limit=2,
        task_delegate_run_limit=4,
    )
    limits = supervisor_limits(settings)
    by_tool = {m.tool_name: m for m in limits}
    assert by_tool[None].run_limit == 10
    assert by_tool["start_async_task"].run_limit == 2
    assert by_tool["task"].run_limit == 4


def test_limits_fall_back_to_defaults_when_settings_missing_fields() -> None:
    # SimpleNamespace without any limit attributes must not raise.
    settings = SimpleNamespace()
    assert [m.run_limit for m in domain_agent_limits(settings)] == [10]
