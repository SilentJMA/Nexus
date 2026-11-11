"""Anthropic Claude provider implementation."""

from __future__ import annotations

import json
from typing import Any, AsyncIterator

import httpx

from app.net import RetryingTransport


class AnthropicProvider:
    """LLM provider backed by the Anthropic Messages API."""

    def __init__(self, model: str, api_key: str = "", base_url: str = "") -> None:
        self.model = model
        self.api_key = api_key
        self.base_url = base_url or "https://api.anthropic.com"
        headers: dict[str, str] = {
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        if self.api_key:
            headers["x-api-key"] = self.api_key
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers=headers,
            timeout=httpx.Timeout(60.0, connect=10.0),
            limits=httpx.Limits(max_connections=200, max_keepalive_connections=50),
            transport=RetryingTransport(),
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
        if not self.api_key:
            raise RuntimeError(
                "No API key configured for Anthropic. "
                "Set ANTHROPIC_API_KEY or configure it in Settings → LLM Providers."
            )
        system_parts: list[str] = []
        api_messages: list[dict[str, Any]] = []
        for msg in messages:
            if msg.get("role") == "system":
                system_parts.append(msg.get("content", ""))
            else:
                api_messages.append({"role": msg["role"], "content": msg.get("content", "")})

        model = kwargs.get("model", self.model)
        payload: dict[str, Any] = {
            "model": model,
            "messages": api_messages,
            "max_tokens": kwargs.get("max_tokens", 4096),
            "stream": True,
        }
        if (temperature := kwargs.get("temperature")) is not None:
            payload["temperature"] = temperature
        if system_parts:
            # The system prompt is the stable prefix of every request, so mark it as a
            # prompt-cache breakpoint. Anthropic only honours it once the prefix reaches
            # the model's minimum (~1k tokens) and silently ignores it below that, so
            # this is safe for short prompts too (e.g. rerank).
            payload["system"] = [
                {
                    "type": "text",
                    "text": "\n\n".join(system_parts),
                    "cache_control": {"type": "ephemeral"},
                }
            ]

        usage: dict[str, int] = {}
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
                etype = event.get("type")
                if etype == "content_block_delta":
                    delta = event.get("delta", {})
                    if text := delta.get("text", ""):
                        yield text
                elif etype == "message_start":
                    usage.update(event.get("message", {}).get("usage", {}) or {})
                elif etype == "message_delta":
                    usage.update(event.get("usage", {}) or {})

        if usage:
            from app import cache

            cache.record_usage(
                "anthropic",
                model,
                input_tokens=int(usage.get("input_tokens", 0) or 0),
                output_tokens=int(usage.get("output_tokens", 0) or 0),
                cache_read=int(usage.get("cache_read_input_tokens", 0) or 0),
                cache_write=int(usage.get("cache_creation_input_tokens", 0) or 0),
            )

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
