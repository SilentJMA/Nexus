# Data Connectors

## Overview

Connectors are the ingestion layer that pulls documents from external sources (Slack, GitHub, Confluence, etc.) into DieKG's embedding tables. Each connector follows the `Connector` protocol defined in `backend/app/connectors/base.py`.

## Connector Protocol

```python
@runtime_checkable
class Connector(Protocol):
    async def configure(self, config: dict[str, Any]) -> None:
        """Initialize with source-specific configuration (API keys, URLs, etc.)."""

    async def fetch(self, watermark: dict[str, Any] | None) -> AsyncIterator[RawDocument]:
        """Yield documents from the source, resuming from the watermark cursor."""

    async def transform(self, doc: RawDocument) -> EmbeddingRow:
        """Convert a raw document into a row ready for embedding and storage."""
```

## Data Structures

### RawDocument

Represents a document as fetched from the source, before any transformation:

```python
@dataclass
class RawDocument:
    source_ref: str                          # Unique ID within the source
    content: str                             # Raw document text
    metadata: dict[str, Any] = {}            # Source-specific metadata
    created_at: datetime | None = None       # When the document was created
    updated_at: datetime | None = None       # When it was last modified
```

### EmbeddingRow

A transformed document ready to be embedded and stored in the database:

```python
@dataclass
class EmbeddingRow:
    source_id: UUID                          # FK to data_sources.id
    source_ref: str                          # Unique ID within the source
    content: str                             # Processed text to embed
    raw_summary: str                         # LLM-generated summary
    metadata: dict[str, Any] = {}            # Preserved/enriched metadata
```

## Watermark-Based Incremental Sync

Each connector tracks its position in the source using an opaque `watermark` dict stored in `data_sources.watermark`. This enables:

- **Resumable sync** — If a sync fails mid-way, the next run picks up from the last watermark
- **Incremental updates** — Only fetch new/changed documents since the last sync
- **Source-specific cursors** — Each source type uses whatever cursor semantics make sense:

| Source Type | Watermark Example |
|-------------|-------------------|
| Slack | `{"oldest_ts": "1709251200.000000"}` |
| GitHub | `{"last_commit_sha": "abc123", "last_pr_updated": "2024-03-01T00:00:00Z"}` |
| Confluence | `{"last_modified": "2024-03-01", "start": 250}` |
| RSS/Web | `{"etag": "abc", "last_modified": "Sat, 01 Mar 2024 00:00:00 GMT"}` |

## Sync Lifecycle

```
1. Scheduler triggers sync for a data_source
2. Set data_sources.sync_status = 'running'
3. Load connector class for the source type
4. Call connector.configure(data_sources.config)
5. Call connector.fetch(data_sources.watermark) → yields RawDocuments
6. For each RawDocument:
   a. Call connector.transform(doc) → EmbeddingRow
   b. Generate embedding via the embed provider
   c. Upsert into the source-type-specific embedding table
7. Update data_sources.watermark with the new cursor position
8. Set data_sources.sync_status = 'idle', update last_sync_at
9. On error: set sync_status = 'error', store message in last_error
```

## Building a Custom Connector

Create a new file in `backend/app/connectors/`:

```python
# backend/app/connectors/notion.py
from app.connectors.base import Connector, RawDocument, EmbeddingRow

class NotionConnector:
    """Connector for Notion workspace pages."""

    async def configure(self, config: dict[str, Any]) -> None:
        self.api_key = config["api_key"]
        self.workspace_id = config.get("workspace_id")
        # Initialize httpx client, etc.

    async def fetch(self, watermark: dict[str, Any] | None) -> AsyncIterator[RawDocument]:
        last_edited = watermark.get("last_edited") if watermark else None
        # Query Notion API for pages modified after last_edited
        async for page in self._list_pages(since=last_edited):
            yield RawDocument(
                source_ref=page["id"],
                content=page["content"],
                metadata={"title": page["title"], "url": page["url"]},
                updated_at=page["last_edited_time"],
            )

    async def transform(self, doc: RawDocument) -> EmbeddingRow:
        return EmbeddingRow(
            source_id=self.source_id,
            source_ref=doc.source_ref,
            content=doc.content,
            raw_summary="",  # Optionally distill via the LLM provider
            metadata=doc.metadata,
        )
```

Then register the connector in the connector registry (when implemented) or reference it by class path in the data source config.

## Current Status

The connector protocol is fully defined, but no concrete connector implementations exist yet. The sync scheduler and background task runner are also not yet implemented. These are the primary items needed to make ingestion work end-to-end.

### What's needed:

1. At least one concrete connector (Slack or GitHub are good starting points)
2. A sync scheduler (APScheduler or Celery) to trigger periodic syncs
3. A connector registry mapping `SourceType` enum values to connector classes
4. The embedding generation step wired into the sync lifecycle
