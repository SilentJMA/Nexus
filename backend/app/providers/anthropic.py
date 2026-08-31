"""Anthropic Claude provider implementation."""

from __future__ import annotations

import json
from typing import Any, AsyncIterator

import httpx


class AnthropicProvider:
    """LLM provider backed by the Anthropic Messages API."""

    def __init__(self, model: str, api_key: str = "", base_url: str = "") -> None:
        self.model = model
        self.api_key = api_key
        self.base_url = base_url or "https://api.anthropic.com"
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            timeout=httpx.Timeout(60.0, connect=10.0),
        )

    async def embed(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
        """Anthropic does not natively support embeddings; returns zero vectors as a fallback."""
        dimension = kwargs.get("dimension", 1536)
        return [[0.0] * dimension for _ in texts]

    async def complete(self, messages: list[dict[str, Any]], **kwargs: Any) -> AsyncIterator[str]:
        """Stream a completion from the Anthropic Messages API."""
        system_parts: list[str] = []
        api_messages: list[dict[str, Any]] = []
        for msg in messages:
            if msg.get("role") == "system":
                system_parts.append(msg.get("content", ""))
            else:
                api_messages.append({"role": msg["role"], "content": msg.get("content", "")})

        payload: dict[str, Any] = {
            "model": kwargs.get("model", self.model),
            "messages": api_messages,
            "max_tokens": kwargs.get("max_tokens", 4096),
            "stream": True,
        }
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)

        async with self._client.stream("POST", "/v1/messages", json=payload) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue
                data = line[6:]
                if data.strip() == "[DONE]":
                    break
                try:
                    event = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if event.get("type") == "content_block_delta":
                    delta = event.get("delta", {})
                    if text := delta.get("text", ""):
                        yield text

    async def rerank(self, query: str, documents: list[str], **kwargs: Any) -> list[dict[str, Any]]:
        """Anthropic does not natively support reranking; returns documents in original order."""
        return [
            {"index": i, "score": 1.0 / (i + 1), "document": doc}
            for i, doc in enumerate(documents)
        ]

    async def close(self) -> None:
        await self._client.aclose()
