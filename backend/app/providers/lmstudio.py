"""LM Studio provider — OpenAI-compatible local inference server."""

from __future__ import annotations

from app.providers.openai_provider import OpenAIProvider


class LMStudioProvider(OpenAIProvider):
    """LM Studio uses the OpenAI-compatible API on a local port."""

    provider_name = "lmstudio"
    # Local server: no prompt-cache billing to measure, and older builds reject
    # unknown request fields, so keep the request shape plain.
    supports_stream_usage = False

    def __init__(self, model: str, api_key: str = "", base_url: str = "") -> None:
        super().__init__(
            model=model,
            api_key=api_key or "lm-studio",
            base_url=base_url or "http://localhost:1234/v1",
        )
