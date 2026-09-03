"""OpenRouter provider — OpenAI-compatible multi-model aggregator."""

from __future__ import annotations

from typing import Any

from app.providers.openai_provider import OpenAIProvider


class OpenRouterProvider(OpenAIProvider):
    """OpenRouter routes requests to many models via one API key."""

    provider_name = "openrouter"

    def __init__(self, model: str, api_key: str = "", base_url: str = "") -> None:
        super().__init__(
            model=model,
            api_key=api_key,
            base_url=base_url or "https://openrouter.ai/api/v1",
        )

    def _prepare_messages(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Mark system messages as prompt-cache breakpoints.

        OpenRouter forwards ``cache_control`` to providers that need an explicit marker
        (Anthropic) and ignores it for those that cache automatically (OpenAI), so one
        message shape serves every model behind it.
        """
        out: list[dict[str, Any]] = []
        for msg in messages:
            content = msg.get("content", "")
            if msg.get("role") == "system" and isinstance(content, str):
                out.append(
                    {
                        "role": "system",
                        "content": [
                            {
                                "type": "text",
                                "text": content,
                                "cache_control": {"type": "ephemeral"},
                            }
                        ],
                    }
                )
            else:
                out.append(msg)
        return out
