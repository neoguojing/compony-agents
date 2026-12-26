"""Shared fixtures.

``build_model`` is a model stand-in that may be *wired* into graphs but never *called*.
Contract tests compile a business's subagents and handlers to check their names and
graph ids; none of that needs inference, and a fixture that reached a real endpoint would
make the contract suite depend on a running LiteLLM/Ollama.
"""

import pytest
from langchain_core.runnables import RunnableLambda


class _BuildOnlyModel:
    """Satisfies graph construction; raises if anything tries to run it."""

    def with_structured_output(self, schema: object, **kwargs: object) -> RunnableLambda:
        return RunnableLambda(lambda _value: {"ok": True})

    def bind_tools(self, tools: object, **kwargs: object) -> "_BuildOnlyModel":
        return self

    def invoke(self, *args: object, **kwargs: object) -> object:
        raise AssertionError("a contract test must not invoke the model")

    async def ainvoke(self, *args: object, **kwargs: object) -> object:
        raise AssertionError("a contract test must not invoke the model")


@pytest.fixture
def build_model() -> object:
    return _BuildOnlyModel()
