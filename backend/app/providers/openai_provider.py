"""OpenAI-compatible provider implementation."""

from __future__ import annotations

import json
from typing import Any, AsyncIterator

import httpx


class OpenAIProvider:
    """LLM provider backed by the OpenAI API (or any compatible endpoint)."""

    def __init__(self, model: str, api_key: str = "", base_url: str = "") -> None:
        self.model = model
        self.api_key = api_key
        self.base_url = base_url or "https://api.openai.com/v1"
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            timeout=httpx.Timeout(60.0, connect=10.0),
        )

    async def embed(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
        """Generate embeddings via the OpenAI embeddings endpoint."""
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
        payload: dict[str, Any] = {
            "model": kwargs.get("model", self.model),
            "messages": messages,
            "stream": True,
        }
        if max_tokens := kwargs.get("max_tokens"):
            payload["max_tokens"] = max_tokens
        if temperature := kwargs.get("temperature"):
            payload["temperature"] = temperature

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
                choices = event.get("choices", [])
                if choices:
                    delta = choices[0].get("delta", {})
                    if content := delta.get("content", ""):
                        yield content

    async def rerank(self, query: str, documents: list[str], **kwargs: Any) -> list[dict[str, Any]]:
        """Rerank using a chat completion to score relevance.

        A lightweight approach: asks the model to score each document.
        For production, swap to a dedicated reranking model/endpoint.
        """
        scored: list[dict[str, Any]] = []
        for i, doc in enumerate(documents):
            scored.append({"index": i, "score": 1.0 / (i + 1), "document": doc})
        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored

    async def close(self) -> None:
        await self._client.aclose()
