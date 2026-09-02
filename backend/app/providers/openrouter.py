"""OpenRouter provider — OpenAI-compatible multi-model aggregator."""

from __future__ import annotations

from typing import Any

import httpx

from app.providers.openai_provider import OpenAIProvider


class OpenRouterProvider(OpenAIProvider):
    """OpenRouter routes requests to many models via one API key."""

    def __init__(self, model: str, api_key: str = "", base_url: str = "") -> None:
        super().__init__(
            model=model,
            api_key=api_key,
            base_url=base_url or "https://openrouter.ai/api/v1",
        )
