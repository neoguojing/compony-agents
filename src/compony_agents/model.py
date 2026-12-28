"""Chat model factory shared by the API and protocol server processes."""

from __future__ import annotations

from typing import TYPE_CHECKING

from langchain_openai import ChatOpenAI

if TYPE_CHECKING:
    from compony_agents.settings import Settings


def create_chat_model(settings: Settings) -> ChatOpenAI:
    """Build the ChatOpenAI client from Settings (disable qwen thinking when configured)."""
    chat_kwargs: dict[str, object] = {}
    if settings.model_disable_thinking:
        chat_kwargs["extra_body"] = {"think": False}
    return ChatOpenAI(
        model=settings.openai_model,
        api_key=settings.litellm_master_key,
        base_url=settings.openai_base_url,
        **chat_kwargs,
    )
