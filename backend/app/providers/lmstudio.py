"""LM Studio provider — OpenAI-compatible local inference server."""

from __future__ import annotations

from app.providers.openai_provider import OpenAIProvider


class LMStudioProvider(OpenAIProvider):
    """LM Studio uses the OpenAI-compatible API on a local port."""

    def __init__(self, model: str, api_key: str = "", base_url: str = "") -> None:
        super().__init__(
            model=model,
            api_key=api_key or "lm-studio",
            base_url=base_url or "http://localhost:1234/v1",
        )
