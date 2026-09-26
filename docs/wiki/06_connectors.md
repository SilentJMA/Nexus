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

### Scheduler and Watchdog

`SyncScheduler` (`backend/app/sync/scheduler.py`) polls `data_sources` every 60 s and starts an `asyncio` task for each source whose `sync_schedule` interval has elapsed; `POST /api/sources/{id}/sync` starts the same task on demand. Each run sets `sync_status = running` and stamps `sync_started_at`.

Two safeguards keep sources from getting stuck in `running`:

| Safeguard | When | Effect |
|-----------|------|--------|
| Orphan reset | Scheduler start-up | Every row still `running` is set to `error` with "Sync was interrupted by a backend restart" — no task can survive a process restart |
| Stale-sync watchdog | Every poll | Rows `running` longer than `app.stale_sync_timeout_minutes` (default 120) are set to `error` with a timeout message; in-process syncs are tracked in a set so a healthy long-running sync is never reset while its task is alive |

Both outcomes surface in the header notifications ("Sync failed: …") and on the Dashboard/Sources pages, and the source can simply be synced again.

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

<!-- BEGIN:AUTOGEN diekg_06_connectors_web-pipeline -->
## Web Ingestion Pipeline

The unified web pipeline (`backend/app/connectors/web_pipeline.py`) auto-detects URL types and routes to the best extraction engine. It is used by `CustomConnector` and `WikiConnector` for all URL-based ingestion.

### Strategy Auto-Detection

The `detect_strategy(url)` function probes each URL via HTTP HEAD request and path analysis:

| Content Type | Engine | Detection Method |
|---|---|---|
| Static HTML | trafilatura | Default — higher quality extraction with rich metadata |
| JS-rendered SPA | crawl4ai | `force_browser: true` in config, or trafilatura fallback |
| PDF | crawl4ai | `.pdf` extension or `application/pdf` content-type |
| RSS/ATOM feed | trafilatura | `.rss`/`.atom`/`.xml` extension or feed XML detected |
| Sitemap | trafilatura | `sitemap` in URL path or sitemap XML detected |
| Deep crawl (full site) | crawl4ai | `deep_crawl: true` in config (BFS/DFS with `max_pages` limit) |

### CrawlConfig

Per-source crawl settings passed to `ingest_url()`:

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `deep_crawl` | `bool` | `False` | Enable multi-page site crawl |
| `max_pages` | `int` | `50` | Maximum pages for deep crawl or sitemap |
| `crawl_strategy` | `str` | `"bfs"` | Deep crawl traversal: `"bfs"` or `"dfs"` |
| `force_browser` | `bool` | `False` | Always use crawl4ai's headless browser |
| `allowed_domains` | `list[str]` | `[]` | Restrict deep crawl to these domains |

### Extraction Engines

**trafilatura** — Lightweight text extraction with superior quality (ROUGE-benchmarked). Extracts metadata: title, author, date, site name, categories, tags. Also handles native RSS/ATOM feed parsing and XML sitemap discovery.

**crawl4ai** — Playwright-based headless browser. Produces `fit_markdown` (BM25-filtered clean markdown). Handles JavaScript-rendered pages, PDFs, and deep crawls with BFS/DFS strategies and checkpoint recovery.

### What sources may reach

Every URL a source supplies goes through `app/ingest_policy.py`: only public `http(s)` destinations are fetched, each redirect hop is re-checked, and link-local addresses (cloud metadata) are always refused. Internal hosts — an intranet Confluence, a self-hosted Jira — must be listed in `ingestion.allowed_internal_hosts` (hostnames, `*.domain` wildcards, or CIDRs). Pages are downloaded through that policy and handed to trafilatura for extraction only; crawl4ai results are dropped when the browser lands on a disallowed host. Custom sources' local `paths` are off unless `ingestion.local_path_roots` names folders, and every file (symlinks included) must resolve inside one. LLM provider URLs are not subject to this — local models on `localhost` keep working.

### Fallback Behavior

For static HTML pages, the pipeline tries trafilatura first. If trafilatura returns insufficient content (< 50 characters), it automatically falls back to crawl4ai's headless browser extraction.

### Usage

```python
from app.connectors.web_pipeline import CrawlConfig, ingest_url

# Single page (auto-detected strategy)
async for doc in ingest_url("https://example.com/page"):
    print(doc.content, doc.metadata)

# Deep crawl with BFS
config = CrawlConfig(deep_crawl=True, max_pages=100, crawl_strategy="bfs")
async for doc in ingest_url("https://docs.example.com", config=config):
    print(doc.source_ref)
```

Sources: [web_pipeline.py](https://github.com/SilentJMA/DieKG/blob/main/cerebras-knowledge/backend/app/connectors/web_pipeline.py)
<!-- END:AUTOGEN diekg_06_connectors_web-pipeline -->

---

<!-- BEGIN:AUTOGEN diekg_06_connectors_implementations -->
## Built-in Connectors

| Connector | Source Type | Dispatch | File | Description |
|-----------|-----------|----------|------|-------------|
| `CustomConnector` | `custom` | `provider="url"` (default) | `custom.py` | URLs (via web pipeline) + local files and directories |
| `GoogleDriveConnector` | `custom` | `provider="google_drive"` | `google_drive.py` | Google Drive folders via service-account JWT; exports Docs → text, Sheets → CSV, Slides → text; nested folder traversal; watermarked by `modifiedTime` |
| `JiraConnector` | `custom` | `provider="jira"` | `jira.py` | Jira Cloud REST API v3; issues + comments with ADF flattening; incremental sync via JQL `updated > "…"` |
| `LinearConnector` | `custom` | `provider="linear"` | `linear.py` | Linear GraphQL API; issues + comments; incremental sync via `updatedAt: {gt: …}` filter |
| `GitHubConnector` | `code` | — | `github.py` | GitHub repositories via REST API |
| `WikiConnector` | `wiki` | — | `wiki.py` | Confluence, Notion, or URL-based wiki crawl |
| `SlackConnector` | `slack` | — | `slack.py` | Slack workspace via Socket Mode |

**Provider dispatch under `custom`.** When multiple connectors share the same `source_type`, the sync scheduler picks one at run time from `data_sources.config.provider`; see `_resolve_connector_cls` in `app/sync/scheduler.py`. This keeps new document ingestors additive — no enum migration or new embedding table per source. Google Drive, Jira and Linear all land in `custom_embeddings` today.
<!-- END:AUTOGEN diekg_06_connectors_implementations -->

---

<!-- BEGIN:AUTOGEN diekg_06_connectors_building-connectors -->
## Building a Custom Connector

Implement the `Connector` protocol to add a new data source:

```python
from app.connectors.base import Connector, RawDocument, EmbeddingRow

class MyConnector:
    async def configure(self, config: dict) -> None:
        self.api_url = config["api_url"]

    async def fetch(self, watermark: dict | None) -> AsyncIterator[RawDocument]:
        yield RawDocument(
            source_ref="https://example.com/doc/1",
            content="Document text...",
            metadata={"title": "Example"},
            updated_at=datetime.now(timezone.utc),
        )

    async def transform(self, doc: RawDocument) -> list[EmbeddingRow]:
        # Chunk and return embedding-ready rows
        ...
```

For URL-based connectors, use the web pipeline instead of writing extraction logic:

```python
from app.connectors.web_pipeline import CrawlConfig, ingest_url

async def fetch(self, watermark):
    async for doc in ingest_url(url, config=CrawlConfig()):
        yield doc
```

### Registration

1. Place your connector in `backend/app/connectors/`
2. Add a new value to the `SourceType` enum in `schema.py` if needed
3. Register the connector class in the connector manager's type map
4. Create a data source via `POST /api/sources` with the appropriate `source_type` and `config`

### Best Practices

- **Watermark discipline**: Always yield documents in chronological order and update the watermark after each batch, not after all documents. This ensures resumability on failure.
- **Chunking**: If documents are large, split them in `transform()` and yield multiple `EmbeddingRow` objects with incrementing `chunk_index`. The embedding model has a token limit.
- **Error handling**: Let exceptions propagate to the sync runner, which will set `sync_status = error`. Don't silently swallow errors.
- **Rate limiting**: Implement backoff in `fetch()` for APIs with rate limits. Use `httpx.AsyncClient` with timeout and retry configuration.

Sources: [base.py](https://github.com/SilentJMA/DieKG/blob/main/cerebras-knowledge/backend/app/connectors/base.py)
<!-- END:AUTOGEN diekg_06_connectors_building-connectors -->

---
