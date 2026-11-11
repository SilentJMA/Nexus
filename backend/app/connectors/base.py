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


class ListingIncomplete(Exception):
    """A connector could not list everything in scope (an error, or a result
    the remote API cut short). Nothing may be deleted on the strength of it."""


def document_ref(source_ref: str) -> str:
    """The document a stored row belongs to: its ``source_ref`` without the
    chunk or summary suffix the chunker adds."""
    base, sep, tail = source_ref.rpartition("#")
    if sep and (tail == "summary" or tail.startswith("chunk-")):
        return base
    return source_ref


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

    # Optional, and deliberately not part of the protocol check:
    #
    #   def list_refs(self) -> AsyncIterator[str] | None
    #
    # Every document currently in scope at the source, as the ``source_ref``
    # that ``fetch`` writes for it (no chunk suffix). Returns ``None`` when
    # this configuration cannot be listed. Raises (``ListingIncomplete`` or the
    # transport's own error) rather than yield a partial listing: the caller
    # deletes whatever is absent.
