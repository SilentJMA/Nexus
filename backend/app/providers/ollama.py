"""Ollama local model provider implementation."""

from __future__ import annotations

import json
from typing import Any, AsyncIterator

import httpx

from app.net import RetryingTransport


class OllamaProvider:
    """LLM provider backed by a local Ollama instance."""

    def __init__(self, model: str, api_key: str = "", base_url: str = "") -> None:
        self.model = model
        self.base_url = base_url or "http://localhost:11434"
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(120.0, connect=10.0),
            limits=httpx.Limits(max_connections=200, max_keepalive_connections=50),
            transport=RetryingTransport(),
        )

    async def embed(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
        """Generate embeddings via the Ollama embeddings endpoint."""
        embeddings: list[list[float]] = []
        model = kwargs.get("model", self.model)
        for text in texts:
            response = await self._client.post(
                "/api/embeddings",
                json={"model": model, "prompt": text},
            )
            response.raise_for_status()
            data = response.json()
            embeddings.append(data.get("embedding", []))
        return embeddings

    async def complete(self, messages: list[dict[str, Any]], **kwargs: Any) -> AsyncIterator[str]:
        """Stream a chat completion from the Ollama API."""
        payload: dict[str, Any] = {
            "model": kwargs.get("model", self.model),
            "messages": messages,
            "stream": True,
        }
        options = dict(kwargs.get("options") or {})
        if (temperature := kwargs.get("temperature")) is not None:
            options.setdefault("temperature", temperature)
        if options:
            payload["options"] = options

        async with self._client.stream("POST", "/api/chat", json=payload) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                message = event.get("message", {})
                if content := message.get("content", ""):
                    yield content
                if event.get("done", False):
                    break

    async def rerank(self, query: str, documents: list[str], **kwargs: Any) -> list[dict[str, Any]]:
        """Rerank documents by asking the model to score relevance."""
        from app.providers.rerank import build_rerank_messages, collect_completion, parse_rerank_response

        messages = build_rerank_messages(query, documents)
        response_text = await collect_completion(self.complete(messages, max_tokens=1024))
        return parse_rerank_response(response_text, len(documents))

    async def list_models(self, **kwargs: Any) -> list[str]:
        """List locally-pulled models from the Ollama /api/tags endpoint."""
        response = await self._client.get("/api/tags")
        response.raise_for_status()
        data = response.json()
        names = [m.get("name") for m in data.get("models", []) if m.get("name")]
        return sorted(set(names))

    async def close(self) -> None:
        await self._client.aclose()
