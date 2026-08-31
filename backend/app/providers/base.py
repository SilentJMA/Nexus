"""Base protocol for LLM providers."""

from __future__ import annotations

from typing import Any, AsyncIterator, Protocol, runtime_checkable


@runtime_checkable
class LLMProvider(Protocol):
    """Protocol that all LLM provider implementations must satisfy."""

    async def embed(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
        """Generate embeddings for a list of texts.

        Returns a list of embedding vectors, one per input text.
        """
        ...

    async def complete(self, messages: list[dict[str, Any]], **kwargs: Any) -> AsyncIterator[str]:
        """Stream a chat completion response.

        Yields string chunks as they arrive from the provider.
        """
        ...

    async def rerank(self, query: str, documents: list[str], **kwargs: Any) -> list[dict[str, Any]]:
        """Rerank documents by relevance to the query.

        Returns a list of dicts with keys: index, score, document.
        Sorted by descending score.
        """
        ...
