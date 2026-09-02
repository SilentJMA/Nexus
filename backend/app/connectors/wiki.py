"""Wiki connector supporting Confluence, Notion, and URL-based wiki ingestion."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, AsyncIterator
from uuid import UUID

import httpx

from app.connectors.base import EmbeddingRow, RawDocument

logger = logging.getLogger(__name__)

CHUNK_SIZE = 1500
CHUNK_OVERLAP = 200


class WikiConnector:
    """Connector for wiki/documentation sources: Confluence, Notion, or URL crawl."""

    def __init__(self, source_id: UUID) -> None:
        self._source_id = source_id
        self._platform: str = "urls"
        self._base_url: str = ""
        self._api_token: str = ""
        self._space_keys: list[str] = []
        self._database_ids: list[str] = []
        self._urls: list[str] = []
        self._client: httpx.AsyncClient | None = None

    async def configure(self, config: dict[str, Any]) -> None:
        self._platform = config.get("platform", "urls")
        self._base_url = config.get("base_url", "").rstrip("/")
        self._api_token = config.get("api_token", "")
        self._space_keys = config.get("space_keys", [])
        self._database_ids = config.get("database_ids", [])
        self._urls = config.get("urls", [])
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(60.0, connect=15.0),
            follow_redirects=True,
        )

    async def fetch(self, watermark: dict[str, Any] | None) -> AsyncIterator[RawDocument]:
        if not self._client:
            raise RuntimeError("Connector not configured")

        if self._platform == "confluence":
            async for doc in self._fetch_confluence(watermark):
                yield doc
        elif self._platform == "notion":
            async for doc in self._fetch_notion(watermark):
                yield doc
        else:
            async for doc in self._fetch_urls(watermark):
                yield doc

    # ------------------------------------------------------------------
    # Confluence
    # ------------------------------------------------------------------

    async def _fetch_confluence(self, watermark: dict[str, Any] | None) -> AsyncIterator[RawDocument]:
        headers = {
            "Authorization": f"Bearer {self._api_token}",
            "Accept": "application/json",
        }

        for space_key in self._space_keys:
            cursor = None
            while True:
                params: dict[str, Any] = {
                    "spaceKey": space_key,
                    "expand": "body.storage,version",
                    "limit": 25,
                }
                if cursor:
                    params["start"] = cursor

                try:
                    resp = await self._client.get(
                        f"{self._base_url}/rest/api/content",
                        headers=headers,
                        params=params,
                    )
                    resp.raise_for_status()
                    data = resp.json()
                except httpx.HTTPError:
                    logger.warning("Confluence API error for space %s", space_key)
                    break

                results = data.get("results", [])
                if not results:
                    break

                for page in results:
                    updated = page.get("version", {}).get("when", "")
                    if watermark and watermark.get("since"):
                        try:
                            page_ts = datetime.fromisoformat(updated.replace("Z", "+00:00"))
                            wm_ts = datetime.fromisoformat(watermark["since"])
                            if page_ts <= wm_ts:
                                continue
                        except (ValueError, TypeError):
                            pass

                    body_html = page.get("body", {}).get("storage", {}).get("value", "")
                    content = _strip_html(body_html)
                    if not content.strip():
                        continue

                    page_url = f"{self._base_url}{page.get('_links', {}).get('webui', '')}"

                    yield RawDocument(
                        source_ref=page_url,
                        content=content,
                        metadata={
                            "platform": "confluence",
                            "space": space_key,
                            "title": page.get("title", ""),
                            "page_id": page.get("id", ""),
                        },
                        updated_at=datetime.now(timezone.utc),
                    )

                next_link = data.get("_links", {}).get("next")
                if not next_link:
                    break
                start_match = re.search(r"start=(\d+)", next_link)
                cursor = int(start_match.group(1)) if start_match else None
                if cursor is None:
                    break

    # ------------------------------------------------------------------
    # Notion
    # ------------------------------------------------------------------

    async def _fetch_notion(self, watermark: dict[str, Any] | None) -> AsyncIterator[RawDocument]:
        headers = {
            "Authorization": f"Bearer {self._api_token}",
            "Notion-Version": "2022-06-28",
            "Content-Type": "application/json",
        }

        for db_id in self._database_ids:
            has_more = True
            start_cursor = None

            while has_more:
                body: dict[str, Any] = {"page_size": 50}
                if start_cursor:
                    body["start_cursor"] = start_cursor

                try:
                    resp = await self._client.post(
                        f"https://api.notion.com/v1/databases/{db_id}/query",
                        headers=headers,
                        json=body,
                    )
                    resp.raise_for_status()
                    data = resp.json()
                except httpx.HTTPError:
                    logger.warning("Notion API error for database %s", db_id)
                    break

                for page in data.get("results", []):
                    page_id = page.get("id", "")
                    page_url = page.get("url", f"https://notion.so/{page_id}")
                    last_edited = page.get("last_edited_time", "")

                    if watermark and watermark.get("since") and last_edited:
                        try:
                            page_ts = datetime.fromisoformat(last_edited.replace("Z", "+00:00"))
                            wm_ts = datetime.fromisoformat(watermark["since"])
                            if page_ts <= wm_ts:
                                continue
                        except (ValueError, TypeError):
                            pass

                    content = await self._fetch_notion_page_content(headers, page_id)
                    if not content.strip():
                        continue

                    title = _extract_notion_title(page)

                    yield RawDocument(
                        source_ref=page_url,
                        content=content,
                        metadata={
                            "platform": "notion",
                            "database_id": db_id,
                            "page_id": page_id,
                            "title": title,
                        },
                        updated_at=datetime.now(timezone.utc),
                    )

                has_more = data.get("has_more", False)
                start_cursor = data.get("next_cursor")

    async def _fetch_notion_page_content(self, headers: dict[str, str], page_id: str) -> str:
        """Fetch all blocks from a Notion page and extract text."""
        blocks_text: list[str] = []
        has_more = True
        start_cursor = None

        while has_more:
            params: dict[str, Any] = {"page_size": 100}
            if start_cursor:
                params["start_cursor"] = start_cursor

            try:
                resp = await self._client.get(
                    f"https://api.notion.com/v1/blocks/{page_id}/children",
                    headers=headers,
                    params=params,
                )
                resp.raise_for_status()
                data = resp.json()
            except httpx.HTTPError:
                break

            for block in data.get("results", []):
                text = _extract_notion_block_text(block)
                if text:
                    blocks_text.append(text)

            has_more = data.get("has_more", False)
            start_cursor = data.get("next_cursor")

        return "\n\n".join(blocks_text)

    # ------------------------------------------------------------------
    # URL crawl
    # ------------------------------------------------------------------

    async def _fetch_urls(self, watermark: dict[str, Any] | None) -> AsyncIterator[RawDocument]:
        for url in self._urls:
            try:
                resp = await self._client.get(url)
                resp.raise_for_status()
            except httpx.HTTPError:
                logger.warning("Failed to fetch wiki URL: %s", url)
                continue

            content_type = resp.headers.get("content-type", "")
            if "html" in content_type:
                content = _strip_html(resp.text)
            else:
                content = resp.text

            if not content.strip():
                continue

            yield RawDocument(
                source_ref=url,
                content=content,
                metadata={
                    "platform": "url",
                    "content_type": content_type.split(";")[0].strip(),
                },
                updated_at=datetime.now(timezone.utc),
            )

    # ------------------------------------------------------------------
    # Transform
    # ------------------------------------------------------------------

    async def transform(self, doc: RawDocument) -> list[EmbeddingRow]:
        chunks = _chunk_text(doc.content, CHUNK_SIZE, CHUNK_OVERLAP)
        rows = []
        for i, chunk in enumerate(chunks):
            rows.append(EmbeddingRow(
                source_id=self._source_id,
                source_ref=doc.source_ref,
                content=chunk,
                raw_summary="",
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


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def _strip_html(html: str) -> str:
    text = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _chunk_text(text: str, size: int, overlap: int) -> list[str]:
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


def _extract_notion_title(page: dict) -> str:
    props = page.get("properties", {})
    for prop in props.values():
        if prop.get("type") == "title":
            title_parts = prop.get("title", [])
            return "".join(t.get("plain_text", "") for t in title_parts)
    return ""


def _extract_notion_block_text(block: dict) -> str:
    block_type = block.get("type", "")
    block_data = block.get(block_type, {})

    if "rich_text" in block_data:
        return "".join(
            t.get("plain_text", "") for t in block_data["rich_text"]
        )

    if block_type == "code":
        lang = block_data.get("language", "")
        code = "".join(t.get("plain_text", "") for t in block_data.get("rich_text", []))
        return f"```{lang}\n{code}\n```"

    if block_type == "image":
        caption = "".join(t.get("plain_text", "") for t in block_data.get("caption", []))
        return f"[Image: {caption}]" if caption else ""

    return ""
