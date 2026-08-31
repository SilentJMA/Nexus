"""Base connector protocol and shared data structures."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, AsyncIterator, Protocol, runtime_checkable
from uuid import UUID


@dataclass
class RawDocument:
    """A document as fetched from a source connector before transformation."""

    source_ref: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass
class EmbeddingRow:
    """A transformed document ready to be embedded and stored."""

    source_id: UUID
    source_ref: str
    content: str
    raw_summary: str
    metadata: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class Connector(Protocol):
    """Protocol for data source connectors (Slack, code repos, wikis, etc.)."""

    async def configure(self, config: dict[str, Any]) -> None:
        """Initialize the connector with source-specific configuration."""
        ...

    async def fetch(self, watermark: dict[str, Any] | None) -> AsyncIterator[RawDocument]:
        """Yield raw documents from the source, resuming from the given watermark.

        The watermark is an opaque dict that the connector uses to track
        its position in the source (e.g., a timestamp, cursor, or page token).
        """
        ...

    async def transform(self, doc: RawDocument) -> EmbeddingRow:
        """Transform a raw document into a row ready for embedding and storage."""
        ...
