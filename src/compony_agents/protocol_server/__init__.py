"""Self-hosted Agent Protocol server for DeepAgents async subagents.

Implements the minimal endpoint contract that the LangGraph SDK (used by
``AsyncSubAgentMiddleware``) calls, so a DeepAgents supervisor can start,
poll, update, and cancel background runs. Each async subagent ``graph_id`` gets
its own server definition (``servers/``) and protocol server process.
"""
