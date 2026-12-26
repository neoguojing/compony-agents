"""Self-hosted Agent Protocol server for DeepAgents async subagents.

Implements the minimal endpoint contract that the LangGraph SDK (used by
``AsyncSubAgentMiddleware``) calls, so a DeepAgents supervisor can start,
poll, update, and cancel background runs against per-business graphs.
"""
