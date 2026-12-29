"""Self-hosted Agent Protocol server for DeepAgents async subagents.

Implements the minimal endpoint contract that the LangGraph SDK (used by
``AsyncSubAgentMiddleware``) calls, so a DeepAgents supervisor can start,
poll, update, and cancel background runs. ``server.py`` is the shared protocol
framework; each business owns a runnable server definition in ``servers/`` and
is started as its own process.
"""
