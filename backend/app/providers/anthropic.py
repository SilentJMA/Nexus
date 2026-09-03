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
        """Anthropic does not offer an embeddings API.

        Use openai, ollama, lmstudio, or openrouter for the embed capability instead.
        """
        raise NotImplementedError(
            "Anthropic does not provide an embeddings endpoint. "
            "Configure a different provider for the 'embed' capability in config.yaml "
            "(e.g. openai, ollama, lmstudio, or openrouter)."
        )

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
        """Rerank documents by asking the model to score relevance."""
        from app.providers.rerank import build_rerank_messages, collect_completion, parse_rerank_response

        messages = build_rerank_messages(query, documents)
        response_text = await collect_completion(self.complete(messages, max_tokens=1024))
        return parse_rerank_response(response_text, len(documents))

    async def list_models(self, **kwargs: Any) -> list[str]:
        """List available models from the Anthropic /v1/models endpoint."""
        response = await self._client.get("/v1/models", params={"limit": 1000})
        response.raise_for_status()
        data = response.json()
        ids = [m.get("id") for m in data.get("data", []) if m.get("id")]
        return sorted(set(ids))

    async def close(self) -> None:
        await self._client.aclose()
