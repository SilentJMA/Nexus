<!-- PAGE_ID: diekg_06_connectors -->
<details>
<summary>📚 Relevant source files</summary>

The following files were used as context for generating this wiki page:

- [base.py:1-51](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/connectors/base.py#L1-L51)
- [schema.py:70-132](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L70-L132)

</details>

# Data Connectors

> **Related Pages**: [[Database Schema|03_database.md]], [[System Architecture|02_architecture.md]]

---

<!-- BEGIN:AUTOGEN diekg_06_connectors_protocol -->
## Connector Protocol

The `Connector` protocol defines the interface all data source connectors must implement ([base.py:27-51](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/connectors/base.py#L27-L51)):

### Methods

| Method | Signature | Description |
|--------|-----------|-------------|
| `configure` | `(config: dict) -> None` | Initialize the connector with source-specific settings ([base.py:37-39](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/connectors/base.py#L37-L39)) |
| `fetch` | `(watermark: dict) -> AsyncIterator[RawDocument]` | Yield documents changed since the watermark ([base.py:41-47](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/connectors/base.py#L41-L47)) |
| `transform` | `(doc: RawDocument) -> EmbeddingRow` | Convert a raw document into an embedding-ready row ([base.py:49-51](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/connectors/base.py#L49-L51)) |

### Data Structures

**RawDocument** — the intermediate representation yielded by `fetch()` ([base.py:8-16](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/connectors/base.py#L8-L16)):

| Field | Type | Description |
|-------|------|-------------|
| `id` | `str` | External document identifier (e.g., Slack message TS, file SHA) |
| `content` | `str` | Raw text content |
| `metadata` | `dict` | Source-specific metadata (author, channel, path, timestamps) |
| `updated_at` | `datetime` | When the document was last modified in the source system |

**EmbeddingRow** — the output of `transform()`, ready for database insertion ([base.py:18-25](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/connectors/base.py#L18-L25)):

| Field | Type | Description |
|-------|------|-------------|
| `content` | `str` | Cleaned and chunked text |
| `metadata` | `dict` | Enriched metadata for the embedding table |
| `document_id` | `str` | External document identifier |
| `chunk_index` | `int` | Position within a multi-chunk document |

Sources: [base.py:1-51](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/connectors/base.py#L1-L51)
<!-- END:AUTOGEN diekg_06_connectors_protocol -->

---

<!-- BEGIN:AUTOGEN diekg_06_connectors_watermark-sync -->
## Watermark-Based Sync

Connectors use an opaque watermark dictionary to track sync progress. The watermark is stored in `data_sources.watermark` as JSONB ([schema.py:123](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L123)) and passed to `fetch()` on each sync cycle.

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Running : Sync triggered
    Running --> FetchingDocs : configure + fetch(watermark)
    FetchingDocs --> Transforming : yield RawDocument
    Transforming --> Embedding : transform to EmbeddingRow
    Embedding --> Upserting : embed + upsert to DB
    Upserting --> FetchingDocs : next document
    FetchingDocs --> UpdateWatermark : no more documents
    UpdateWatermark --> Idle : save watermark + set idle
    Running --> Error : exception
    Error --> Idle : retry / manual reset
```

### Sync Lifecycle

1. **Trigger**: The scheduler or manual API call sets `sync_status = running` ([schema.py:118](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L118))
2. **Configure**: Connector receives `data_sources.config` (JSONB with credentials, URLs, channels)
3. **Fetch**: `fetch(watermark)` yields only documents changed since the watermark position
4. **Transform + Embed**: Each `RawDocument` is converted to `EmbeddingRow`, embedded, and upserted
5. **Watermark Update**: New watermark is written to `data_sources.watermark`
6. **Complete**: `sync_status = idle`, `last_sync_at` updated ([schema.py:119-120](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L119-L120))

### Watermark Semantics by Source Type

| Source Type | Watermark Key | Example Value | Meaning |
|-------------|--------------|---------------|---------|
| Slack | `oldest_ts` | `"1719849600.000000"` | Slack message timestamp cursor |
| GitHub | `commit_sha` | `"abc123..."` | Last processed commit |
| Confluence | `cursor` | `"eyJhbGci..."` | API pagination token |
| Notion | `last_edited_time` | `"2024-07-01T00:00:00Z"` | ISO timestamp filter |
| Google Docs | `page_token` | `"CAE..."` | Drive API page token |

Sources: [schema.py:70-132](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L70-L132), [base.py:41-47](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/connectors/base.py#L41-L47)
<!-- END:AUTOGEN diekg_06_connectors_watermark-sync -->

---

<!-- BEGIN:AUTOGEN diekg_06_connectors_building-connectors -->
## Building a Custom Connector

Here is a complete example of a custom connector for an RSS feed:

```python
from datetime import datetime
from typing import AsyncIterator
from dataclasses import dataclass
import httpx

from .base import Connector, RawDocument, EmbeddingRow


class RSSConnector:
    """Connector for RSS/Atom feeds."""

    def configure(self, config: dict) -> None:
        self.feed_url = config["feed_url"]
        self.client = httpx.AsyncClient()

    async def fetch(self, watermark: dict) -> AsyncIterator[RawDocument]:
        last_seen = watermark.get("last_published")
        response = await self.client.get(self.feed_url)
        entries = parse_feed(response.text)  # your XML parser

        for entry in entries:
            if last_seen and entry.published <= last_seen:
                continue
            yield RawDocument(
                id=entry.link,
                content=entry.summary,
                metadata={
                    "title": entry.title,
                    "author": entry.author,
                    "feed_url": self.feed_url,
                },
                updated_at=entry.published,
            )

    def transform(self, doc: RawDocument) -> EmbeddingRow:
        return EmbeddingRow(
            content=f"{doc.metadata['title']}\n\n{doc.content}",
            metadata=doc.metadata,
            document_id=doc.id,
            chunk_index=0,
        )
```

### Registration

1. Place your connector in `backend/app/connectors/`
2. Add a new value to the `SourceType` enum in `schema.py` if needed ([schema.py:14-15](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L14-L15))
3. Register the connector class in the connector manager's type map
4. Create a data source via `POST /api/sources` with the appropriate `source_type` and `config`

### Best Practices

- **Watermark discipline**: Always yield documents in chronological order and update the watermark after each batch, not after all documents. This ensures resumability on failure.
- **Chunking**: If documents are large, split them in `transform()` and yield multiple `EmbeddingRow` objects with incrementing `chunk_index`. The embedding model has a token limit.
- **Error handling**: Let exceptions propagate to the sync runner, which will set `sync_status = error`. Don't silently swallow errors.
- **Rate limiting**: Implement backoff in `fetch()` for APIs with rate limits. Use `httpx.AsyncClient` with timeout and retry configuration.

Sources: [base.py:1-51](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/connectors/base.py#L1-L51), [schema.py:14-15](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L14-L15)
<!-- END:AUTOGEN diekg_06_connectors_building-connectors -->

---
