"""Wiki connector supporting Confluence, Notion, and URL-based wiki ingestion.

Confluence config::

    {
        "platform": "confluence",
        "base_url": "https://acme.atlassian.net",   # "/wiki" is added on Cloud
        "email": "user@acme.com",   # Cloud. Omit on Data Center to use a PAT.
        "api_token": "<token>",
        "space_keys": ["ENG", "OPS"]
    }
"""

from __future__ import annotations

import html
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, AsyncIterator
from uuid import UUID

import httpx

from app.ingest_policy import GuardedTransport
from app.net import RetryingTransport

from app.connectors.base import EmbeddingRow, RawDocument
from app.connectors.chunking import chunk_markdown, chunks_to_rows
from app.connectors.jira import atlassian_auth_header, is_atlassian_cloud
from app.connectors.web_pipeline import CrawlConfig, IngestReport, ingest_url

logger = logging.getLogger(__name__)


class WikiConnector:
    """Connector for wiki/documentation sources: Confluence, Notion, or URL crawl."""

    def __init__(self, source_id: UUID) -> None:
        self._source_id = source_id
        self._platform: str = "urls"
        self._base_url: str = ""
        self._api_token: str = ""
        self._email: str = ""
        self._space_keys: list[str] = []
        self._database_ids: list[str] = []
        self._urls: list[str] = []
        self._client: httpx.AsyncClient | None = None
        self._fetch_started: datetime | None = None
        self.report = IngestReport()

    async def configure(self, config: dict[str, Any]) -> None:
        self._platform = config.get("platform", "urls")
        self._base_url = str(config.get("base_url") or "").strip().rstrip("/")
        # "token" / "api_key" are accepted for configs written before the
        # field was standardised on api_token.
        self._api_token = str(
            config.get("api_token") or config.get("token") or config.get("api_key") or ""
        ).strip()
        self._email = str(config.get("email") or "").strip()
        self._space_keys = [str(k).strip() for k in config.get("space_keys", []) if str(k).strip()]
        self._database_ids = config.get("database_ids", [])
        self._urls = config.get("urls", [])

        if self._platform == "confluence":
            if not self._base_url or not self._api_token:
                raise ValueError("confluence requires base_url and api_token")
            if not self._space_keys:
                raise ValueError("confluence requires at least one space key")
            self._base_url = confluence_api_root(self._base_url)
            if is_atlassian_cloud(self._base_url) and not self._email:
                raise ValueError("Confluence Cloud requires the account email alongside the API token")
        elif self._platform == "notion" and not self._api_token:
            raise ValueError("notion requires api_token")

        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(60.0, connect=15.0),
            follow_redirects=True,
            # base_url is source-supplied (self-hosted Confluence): policy-checked.
            transport=GuardedTransport(RetryingTransport()),
        )

    @property
    def incomplete(self) -> bool:
        """Some URL could not be read this time: nothing may be removed on the strength of this sync."""
        return not self.report.complete

    @property
    def fetches_everything(self) -> bool:
        """A URL crawl returns every page each time; the others only what changed."""
        return self._platform not in ("confluence", "notion")

    async def fetch(self, watermark: dict[str, Any] | None) -> AsyncIterator[RawDocument]:
        if not self._client:
            raise RuntimeError("Connector not configured")
        self._fetch_started = datetime.now(timezone.utc)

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
        """Yield pages changed since the watermark, via CQL search.

        ``/content/search`` is the one content-listing endpoint that behaves
        the same on Cloud and Data Center and filters by modification time
        server-side. Pagination follows ``_links.next`` verbatim (a cursor on
        Cloud, an offset on Data Center). Errors raise — a sync that cannot
        read Confluence must show as failed, not as "0 documents".
        """
        headers = {
            "Authorization": atlassian_auth_header(self._email, self._api_token),
            "Accept": "application/json",
        }
        since: datetime | None = None
        if watermark and watermark.get("since"):
            try:
                since = datetime.fromisoformat(str(watermark["since"]))
            except ValueError:
                since = None

        for space_key in self._space_keys:
            url: str | None = f"{self._base_url}/rest/api/content/search"
            params: dict[str, Any] | None = {
                "cql": _confluence_cql(space_key, since),
                "expand": "body.storage,version",
                "limit": 50,
            }
            while url:
                resp = await self._client.get(url, headers=headers, params=params)
                _raise_for_confluence(resp, space_key)
                data = resp.json()

                for page in data.get("results", []):
                    doc = _confluence_page_to_document(page, self._base_url, space_key)
                    if doc is None:
                        continue
                    # CQL dates are minute-granular in the user's timezone, so
                    # the query over-fetches; this is the exact filter.
                    if since and doc.updated_at and doc.updated_at <= since:
                        continue
                    yield doc

                next_link = (data.get("_links") or {}).get("next")
                url = f"{self._base_url}{next_link}" if next_link else None
                params = None  # the next link carries its own query string

    def list_refs(self) -> AsyncIterator[str] | None:
        """Every Confluence page currently in the configured spaces."""
        if self._platform != "confluence":
            return None
        return self._list_confluence_refs()

    async def _list_confluence_refs(self) -> AsyncIterator[str]:
        if not self._client:
            raise RuntimeError("Connector not configured")
        headers = {
            "Authorization": atlassian_auth_header(self._email, self._api_token),
            "Accept": "application/json",
        }
        for space_key in self._space_keys:
            url: str | None = f"{self._base_url}/rest/api/content/search"
            # No ``expand``: ids and links only, never page bodies.
            params: dict[str, Any] | None = {"cql": _confluence_cql(space_key, None), "limit": 200}
            while url:
                resp = await self._client.get(url, headers=headers, params=params)
                _raise_for_confluence(resp, space_key)
                data = resp.json()
                for page in data.get("results", []):
                    yield _confluence_ref(page, self._base_url)
                next_link = (data.get("_links") or {}).get("next")
                url = f"{self._base_url}{next_link}" if next_link else None
                params = None

    # ------------------------------------------------------------------
    # Notion
    # ------------------------------------------------------------------

    async def _fetch_notion(self, watermark: dict[str, Any] | None) -> AsyncIterator[RawDocument]:
        if not self._api_token:
            logger.error("Notion API token is not configured — skipping sync")
            return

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
        crawl_config = CrawlConfig(max_pages=50)
        self.report = IngestReport()
        for url in self._urls:
            async for doc in ingest_url(url, config=crawl_config, report=self.report):
                doc.metadata["platform"] = "url"
                yield doc

    # ------------------------------------------------------------------
    # Transform
    # ------------------------------------------------------------------

    async def transform(self, doc: RawDocument) -> list[EmbeddingRow]:
        chunks = chunk_markdown(doc.content)
        return chunks_to_rows(doc, chunks, self._source_id)

    def get_watermark(self) -> dict[str, Any]:
        # The moment fetch() began, not "now": a page edited while the sync
        # was running must be picked up by the next one.
        started = self._fetch_started or datetime.now(timezone.utc)
        return {"since": started.isoformat()}

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def _strip_html(markup: str) -> str:
    # Confluence code macros keep their body in CDATA — keep the body.
    text = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r" \1 ", markup, flags=re.DOTALL)
    text = re.sub(r"<script[^>]*>.*?</script>", "", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text).replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def confluence_api_root(base_url: str) -> str:
    """Normalise a Confluence base URL to the root the REST API hangs off.

    Cloud serves Confluence under ``/wiki`` (``https://acme.atlassian.net/wiki``);
    people paste the bare site URL, a page URL, or the right thing. Data
    Center URLs are left as given apart from a trailing slash.
    """
    url = base_url.strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        url = f"https://{url}"
    if is_atlassian_cloud(url):
        parsed = httpx.URL(url)
        return f"{parsed.scheme}://{parsed.host}/wiki"
    return url


def _confluence_cql(space_key: str, since: datetime | None) -> str:
    escaped = space_key.replace("\\", "\\\\").replace('"', '\\"')
    cql = f'space = "{escaped}" AND type = page'
    if since is not None:
        # Step back a day: CQL reads the literal in the user's timezone.
        safe = since.astimezone(timezone.utc) - timedelta(days=1)
        cql += f' AND lastmodified >= "{safe.strftime("%Y-%m-%d %H:%M")}"'
    return cql + " ORDER BY lastmodified ASC"


def _confluence_ref(page: dict[str, Any], base_url: str) -> str:
    webui = (page.get("_links") or {}).get("webui", "")
    return f"{base_url}{webui}" if webui else f"{base_url}/pages/{page.get('id', '')}"


def _confluence_page_to_document(
    page: dict[str, Any], base_url: str, space_key: str,
) -> RawDocument | None:
    body = _strip_html(((page.get("body") or {}).get("storage") or {}).get("value", ""))
    if not body:
        return None
    title = str(page.get("title") or "").strip()
    updated_at: datetime | None = None
    when = (page.get("version") or {}).get("when") or ""
    if when:
        try:
            updated_at = datetime.fromisoformat(when.replace("Z", "+00:00"))
        except ValueError:
            updated_at = None
    return RawDocument(
        source_ref=_confluence_ref(page, base_url),
        content=f"# {title}\n\n{body}" if title else body,
        metadata={
            "platform": "confluence",
            "space": space_key,
            "title": title,
            "page_id": page.get("id", ""),
            "version": (page.get("version") or {}).get("number"),
        },
        updated_at=updated_at or datetime.now(timezone.utc),
    )


def _raise_for_confluence(resp: httpx.Response, space_key: str) -> None:
    if resp.status_code < 400:
        return
    hints = {
        400: f"Confluence rejected the query for space {space_key!r} — check the space key",
        401: "authentication failed — on Cloud use your account email plus an API token; "
             "on Data Center leave the email empty and use a personal access token",
        403: f"the account cannot view space {space_key!r}",
        404: "the REST API was not found at this base URL — on Cloud it is https://<site>.atlassian.net/wiki",
    }
    raise RuntimeError("Confluence: " + hints.get(resp.status_code, f"HTTP {resp.status_code}"))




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
