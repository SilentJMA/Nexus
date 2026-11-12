"""Custom document connector for URLs, files, and raw text."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, AsyncIterator
from uuid import UUID

from app.connectors.base import EmbeddingRow, RawDocument
from app.connectors.chunking import chunk_markdown, chunks_to_rows
from app.connectors.web_pipeline import CrawlConfig, IngestReport, ingest_url
from app.ingest_policy import BlockedDestinationError, check_local_path

logger = logging.getLogger(__name__)
MAX_FILE_SIZE = 500_000
MAX_DOCUMENT_FILE_SIZE = 50_000_000
_DOCUMENT_SUFFIXES = {".pdf", ".docx", ".pptx", ".xlsx"}


class CustomConnector:
    """Connector for arbitrary documents: URLs, local files, or inline text."""

    def __init__(self, source_id: UUID) -> None:
        self._source_id = source_id
        self._urls: list[str] = []
        self._paths: list[str] = []
        self._tags: dict[str, str] = {}
        self._crawl_config: CrawlConfig = CrawlConfig()
        self.report = IngestReport()

    async def configure(self, config: dict[str, Any]) -> None:
        self._urls = config.get("urls", [])
        self._paths = config.get("paths", [])
        self._tags = config.get("tags", {})
        self._crawl_config = CrawlConfig(
            deep_crawl=config.get("deep_crawl", False),
            max_pages=config.get("max_pages", 50),
            crawl_strategy=config.get("crawl_strategy", "bfs"),
            force_browser=config.get("force_browser", False),
            allowed_domains=config.get("allowed_domains", []),
        )

    @property
    def fetches_everything(self) -> bool:
        """URLs are crawled in full every time; local paths only yield changed files."""
        return bool(self._urls) and not self._paths

    @property
    def incomplete(self) -> bool:
        """Some URL could not be read this time: nothing may be removed on the strength of this sync."""
        return not self.report.complete

    async def fetch(self, watermark: dict[str, Any] | None) -> AsyncIterator[RawDocument]:
        self.report = IngestReport()
        last_sync = None
        if watermark and watermark.get("since"):
            last_sync = datetime.fromisoformat(watermark["since"])

        for url in self._urls:
            async for doc in self._fetch_url(url, last_sync):
                doc.metadata.update(self._tags)
                yield doc

        for path_str in self._paths:
            async for doc in self._fetch_path(path_str, last_sync):
                yield doc

    async def _fetch_url(
        self, url: str, since: datetime | None
    ) -> AsyncIterator[RawDocument]:
        """Fetch documents from a URL using the web ingestion pipeline."""
        async for doc in ingest_url(url, config=self._crawl_config, report=self.report):
            doc.metadata["type"] = "url"
            yield doc

    async def _fetch_path(
        self, path_str: str, since: datetime | None
    ) -> AsyncIterator[RawDocument]:
        """Fetch documents from a local file or directory under ``ingestion.local_path_roots``."""
        path = check_local_path(path_str)  # raises: a disallowed path fails the sync
        if not path.exists():
            logger.warning("Path does not exist: %s", path_str)
            return

        files = [path] if path.is_file() else list(path.rglob("*"))

        for file in files:
            if not file.is_file():
                continue
            try:
                check_local_path(file)  # a symlink inside the root may point outside it
            except BlockedDestinationError as exc:
                logger.warning("Skipping %s: %s", file, exc)
                continue
            limit = MAX_DOCUMENT_FILE_SIZE if file.suffix.lower() in _DOCUMENT_SUFFIXES else MAX_FILE_SIZE
            if file.stat().st_size > limit:
                continue

            mtime = datetime.fromtimestamp(file.stat().st_mtime, tz=timezone.utc)
            if since and mtime <= since:
                continue

            try:
                if file.suffix.lower() in _DOCUMENT_SUFFIXES:
                    # PDF and Office files through the document parser, not
                    # read as text (which indexed their binary contents).
                    from app.ingest.document_parser import DocumentParser

                    content = (await asyncio.to_thread(DocumentParser().parse, file)).text
                else:
                    content = file.read_text(encoding="utf-8", errors="replace")
            except Exception:
                logger.warning("Failed to read file: %s", file)
                continue

            if not content.strip():
                continue

            yield RawDocument(
                source_ref=f"file://{file.resolve()}",
                content=content,
                metadata={
                    "type": "file",
                    "path": str(file),
                    "extension": file.suffix,
                    **self._tags,
                },
                created_at=datetime.fromtimestamp(file.stat().st_ctime, tz=timezone.utc),
                updated_at=mtime,
            )

    async def transform(self, doc: RawDocument) -> list[EmbeddingRow]:
        chunks = chunk_markdown(doc.content)
        return chunks_to_rows(doc, chunks, self._source_id)

    def get_watermark(self) -> dict[str, Any]:
        return {"since": datetime.now(timezone.utc).isoformat()}

    async def close(self) -> None:
        pass


