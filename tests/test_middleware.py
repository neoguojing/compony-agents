import asyncio
from types import SimpleNamespace

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from compony_agents.middleware import LoggingMiddleware


def test_before_and_after_model_log_state(capsys) -> None:
    middleware = LoggingMiddleware()
    runtime = SimpleNamespace()
    state = {"messages": [HumanMessage(content="hello prompt")]}

    assert middleware.before_model(state, runtime) is None  # type: ignore[arg-type]
    output = capsys.readouterr().out
    assert "about to call model with 1 messages" in output
    assert "hello prompt" in output

    response_state = {"messages": [*state["messages"], AIMessage(content="model reply")]}
    assert middleware.after_model(response_state, runtime) is None  # type: ignore[arg-type]
    output = capsys.readouterr().out
    assert "model returned" in output
    assert "model reply" in output


def test_async_hooks_log_state(capsys) -> None:
    middleware = LoggingMiddleware()
    runtime = SimpleNamespace()
    state = {"messages": [HumanMessage(content="async prompt")]}
    response_state = {"messages": [AIMessage(content="async reply")]}

    assert asyncio.run(middleware.abefore_model(state, runtime)) is None  # type: ignore[arg-type]
    assert asyncio.run(middleware.aafter_model(response_state, runtime)) is None  # type: ignore[arg-type]
    output = capsys.readouterr().out
    assert "abefore_model" in output and "async prompt" in output
    assert "aafter_model" in output and "async reply" in output


def test_wrap_model_call_logs_full_prompt_and_tools(capsys) -> None:
    middleware = LoggingMiddleware()
    request = SimpleNamespace(
        system_message=SystemMessage(content="system instructions"),
        messages=[HumanMessage(content="user question")],
        tools=[SimpleNamespace(name="search_resumes")],
    )
    sentinel = object()
    calls: list[object] = []

    def handler(value: object) -> object:
        calls.append(value)
        return sentinel

    result = middleware.wrap_model_call(request, handler)  # type: ignore[arg-type, return-value]
    output = capsys.readouterr().out

    assert result is sentinel
    assert calls == [request]
    assert "prompt sent to model" in output
    assert "system instructions" in output
    assert "user question" in output
    assert "search_resumes" in output


def test_awrap_model_call_logs_and_awaits_handler(capsys) -> None:
    middleware = LoggingMiddleware()
    request = SimpleNamespace(
        system_message=None,
        messages=[HumanMessage(content="async user question")],
        tools=[],
    )
    sentinel = object()

    async def handler(value: object) -> object:
        return sentinel

    result = asyncio.run(
        middleware.awrap_model_call(request, handler)  # type: ignore[arg-type]
    )
    output = capsys.readouterr().out

    assert result is sentinel
    assert "awrap_model_call" in output
    assert "async user question" in output
    assert "(none)" in output


def test_tool_calls_are_logged_in_response(capsys) -> None:
    middleware = LoggingMiddleware()
    runtime = SimpleNamespace()
    state = {
        "messages": [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "start_async_task",
                        "args": {"graph_id": "resume.pdf_parse"},
                        "id": "call-1",
                        "type": "tool_call",
                    }
                ],
            )
        ]
    }

    middleware.after_model(state, runtime)  # type: ignore[arg-type]
    output = capsys.readouterr().out
    assert "tool_calls" in output
    assert "start_async_task" in output


def test_middleware_runs_in_a_real_agent_call(capsys) -> None:
    from langchain.agents import create_agent
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel

    model = FakeMessagesListChatModel(responses=[AIMessage(content="agent answer")])
    agent = create_agent(
        model=model,
        system_prompt="REAL SYSTEM PROMPT",
        middleware=[LoggingMiddleware()],
    )

    result = agent.invoke({"messages": [HumanMessage(content="REAL USER PROMPT")]})

    assert result["messages"][-1].content == "agent answer"
    output = capsys.readouterr().out
    assert "REAL SYSTEM PROMPT" in output
    assert "REAL USER PROMPT" in output
    assert "agent answer" in output
