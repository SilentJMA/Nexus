"""Custom document connector for URLs, files, and raw text."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator
from uuid import UUID

import httpx

from app.connectors.base import EmbeddingRow, RawDocument

logger = logging.getLogger(__name__)

CHUNK_SIZE = 1500
CHUNK_OVERLAP = 200
MAX_FILE_SIZE = 500_000


class CustomConnector:
    """Connector for arbitrary documents: URLs, local files, or inline text."""

    def __init__(self, source_id: UUID) -> None:
        self._source_id = source_id
        self._urls: list[str] = []
        self._paths: list[str] = []
        self._tags: dict[str, str] = {}
        self._client: httpx.AsyncClient | None = None

    async def configure(self, config: dict[str, Any]) -> None:
        self._urls = config.get("urls", [])
        self._paths = config.get("paths", [])
        self._tags = config.get("tags", {})
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=10.0),
            follow_redirects=True,
        )

    async def fetch(self, watermark: dict[str, Any] | None) -> AsyncIterator[RawDocument]:
        if not self._client:
            raise RuntimeError("Connector not configured")

        last_sync = None
        if watermark and watermark.get("since"):
            last_sync = datetime.fromisoformat(watermark["since"])

        for url in self._urls:
            doc = await self._fetch_url(url, last_sync)
            if doc is not None:
                yield doc

        for path_str in self._paths:
            async for doc in self._fetch_path(path_str, last_sync):
                yield doc

    async def _fetch_url(
        self, url: str, since: datetime | None
    ) -> RawDocument | None:
        """Fetch a document from a URL."""
        try:
            response = await self._client.get(url)
            response.raise_for_status()
        except httpx.HTTPError:
            logger.warning("Failed to fetch URL: %s", url)
            return None

        content_type = response.headers.get("content-type", "")
        text = self._extract_text(response.text, content_type)
        if not text or len(text) > MAX_FILE_SIZE:
            return None

        return RawDocument(
            source_ref=url,
            content=text,
            metadata={
                "type": "url",
                "content_type": content_type.split(";")[0].strip(),
                **self._tags,
            },
            updated_at=datetime.now(timezone.utc),
        )

    async def _fetch_path(
        self, path_str: str, since: datetime | None
    ) -> AsyncIterator[RawDocument]:
        """Fetch documents from a local file or directory."""
        path = Path(path_str)
        if not path.exists():
            logger.warning("Path does not exist: %s", path_str)
            return

        files = [path] if path.is_file() else list(path.rglob("*"))

        for file in files:
            if not file.is_file():
                continue
            if file.stat().st_size > MAX_FILE_SIZE:
                continue

            mtime = datetime.fromtimestamp(file.stat().st_mtime, tz=timezone.utc)
            if since and mtime <= since:
                continue

            try:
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

    def _extract_text(self, raw: str, content_type: str) -> str:
        """Extract plain text from HTML or return as-is for text types."""
        if "html" in content_type:
            return _strip_html(raw)
        return raw

    async def transform(self, doc: RawDocument) -> list[EmbeddingRow]:
        """Split a document into chunks for embedding."""
        chunks = _chunk_text(doc.content, CHUNK_SIZE, CHUNK_OVERLAP)
        rows = []
        for i, chunk in enumerate(chunks):
            rows.append(EmbeddingRow(
                source_id=self._source_id,
                source_ref=doc.source_ref,
                content=chunk,
                raw_summary=f"{doc.source_ref} (chunk {i + 1}/{len(chunks)})",
                metadata={
                    **doc.metadata,
                    "chunk_index": i,
                    "total_chunks": len(chunks),
                },
            ))
        return rows

    def get_watermark(self) -> dict[str, Any]:
        return {"since": datetime.now(timezone.utc).isoformat()}

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()


def _strip_html(html: str) -> str:
    """Remove HTML tags and collapse whitespace."""
    text = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _chunk_text(text: str, size: int, overlap: int) -> list[str]:
    """Split text into overlapping chunks, preferring paragraph/line boundaries."""
    if len(text) <= size:
        return [text]

    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = start + size
        if end < len(text):
            for sep in ["\n\n", "\n", ". ", " "]:
                boundary = text.rfind(sep, start + size // 2, end)
                if boundary != -1:
                    end = boundary + len(sep)
                    break
        chunks.append(text[start:end])
        start = end - overlap
    return chunks
