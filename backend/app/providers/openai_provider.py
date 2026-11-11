"""OpenAI-compatible provider implementation."""

from __future__ import annotations

import json
from typing import Any, AsyncIterator

import httpx

from app.net import RetryingTransport


def _is_local(base_url: str) -> bool:
    """Local OpenAI-compatible servers (LM Studio, vLLM, ...) don't need an API key."""
    return any(h in base_url for h in ("localhost", "127.0.0.1", "host.docker.internal"))


class OpenAIProvider:
    """LLM provider backed by the OpenAI API (or any compatible endpoint)."""

    # Name used in usage logs / counters; subclasses override.
    provider_name = "openai"
    # Whether the endpoint accepts ``stream_options.include_usage`` (OpenAI and
    # OpenRouter do; some local OpenAI-compatible servers reject unknown fields).
    supports_stream_usage = True

    def __init__(self, model: str, api_key: str = "", base_url: str = "") -> None:
        self.model = model
        self.api_key = api_key
        self.base_url = base_url or "https://api.openai.com/v1"
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers=headers,
            timeout=httpx.Timeout(60.0, connect=10.0),
            limits=httpx.Limits(max_connections=200, max_keepalive_connections=50),
            transport=RetryingTransport(),
        )

    async def embed(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
        """Generate embeddings via the OpenAI embeddings endpoint."""
        if not self.api_key and not _is_local(self.base_url):
            raise RuntimeError(
                f"No API key configured for {self.provider_name} embed provider. "
                "Set the key in Settings → LLM Providers."
            )
        payload: dict[str, Any] = {
            "model": kwargs.get("model", self.model),
            "input": texts,
        }
        if encoding_format := kwargs.get("encoding_format"):
            payload["encoding_format"] = encoding_format

        response = await self._client.post("/embeddings", json=payload)
        response.raise_for_status()
        data = response.json()
        results = sorted(data["data"], key=lambda x: x["index"])
        return [item["embedding"] for item in results]

    async def complete(self, messages: list[dict[str, Any]], **kwargs: Any) -> AsyncIterator[str]:
        """Stream a chat completion from the OpenAI API."""
        if not self.api_key and not _is_local(self.base_url):
            raise RuntimeError(
                f"No API key configured for {self.provider_name}. "
                "Set the key in Settings → LLM Providers."
            )
        model = kwargs.get("model", self.model)
        payload: dict[str, Any] = {
            "model": model,
            "messages": self._prepare_messages(messages),
            "stream": True,
        }
        if max_tokens := kwargs.get("max_tokens"):
            payload["max_tokens"] = max_tokens
        if (temperature := kwargs.get("temperature")) is not None:
            payload["temperature"] = temperature
        if self.supports_stream_usage:
            # Ask for the trailing usage chunk so cached-prefix tokens are measurable.
            payload["stream_options"] = {"include_usage": True}

        usage: dict[str, Any] = {}
        async with self._client.stream("POST", "/chat/completions", json=payload) as response:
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
                if event.get("usage"):
                    usage = event["usage"]
                choices = event.get("choices", [])
                if choices:
                    delta = choices[0].get("delta", {})
                    if content := delta.get("content", ""):
                        yield content

        if usage:
            from app import cache

            details = usage.get("prompt_tokens_details") or {}
            cache.record_usage(
                self.provider_name,
                model,
                input_tokens=int(usage.get("prompt_tokens", 0) or 0),
                output_tokens=int(usage.get("completion_tokens", 0) or 0),
                cache_read=int(details.get("cached_tokens", 0) or 0),
            )

    def _prepare_messages(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Hook for subclasses to reshape messages (e.g. add cache markers)."""
        return messages

    async def rerank(self, query: str, documents: list[str], **kwargs: Any) -> list[dict[str, Any]]:
        """Rerank documents by asking the model to score relevance."""
        from app.providers.rerank import build_rerank_messages, collect_completion, parse_rerank_response

        messages = build_rerank_messages(query, documents)
        response_text = await collect_completion(self.complete(messages, max_tokens=1024))
        return parse_rerank_response(response_text, len(documents))

    async def list_models(self, **kwargs: Any) -> list[str]:
        """List available model ids from the OpenAI-compatible /models endpoint."""
        response = await self._client.get("/models")
        response.raise_for_status()
        data = response.json()
        items = data.get("data", data) if isinstance(data, dict) else data
        ids: list[str] = []
        for item in items or []:
            if isinstance(item, dict):
                mid = item.get("id") or item.get("name")
                if mid:
                    ids.append(str(mid))
            elif isinstance(item, str):
                ids.append(item)
        return sorted(set(ids))

    async def close(self) -> None:
        await self._client.aclose()
