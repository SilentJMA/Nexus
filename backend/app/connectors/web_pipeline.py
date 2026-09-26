"""Unified web ingestion pipeline using crawl4ai + trafilatura.

Auto-routes URLs to the best extraction engine:
  - RSS/ATOM/sitemap → trafilatura (native feed/sitemap parsing)
  - Static HTML       → trafilatura (higher extraction quality)
  - JS-heavy/SPA      → crawl4ai   (headless browser rendering)
  - PDF               → crawl4ai   (PDF extraction strategy)
  - Deep crawl (site) → crawl4ai   (BFS/DFS with checkpoint recovery)
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, AsyncIterator
from urllib.parse import urlparse

import httpx

from app.connectors.base import RawDocument
from app.ingest_policy import BlockedDestinationError, check_url, guarded_client

logger = logging.getLogger(__name__)

MAX_CONTENT_SIZE = 500_000
MAX_DOWNLOAD_SIZE = 10_000_000
_MIN_CONTENT_LENGTH = 200


class Strategy(str, Enum):
    TRAFILATURA = "trafilatura"
    CRAWL4AI = "crawl4ai"
    FEED = "feed"
    SITEMAP = "sitemap"
    DEEP_CRAWL = "deep_crawl"
    PDF = "pdf"


@dataclass
class CrawlConfig:
    """Per-source crawl configuration."""

    deep_crawl: bool = False
    max_pages: int = 50
    crawl_strategy: str = "bfs"
    force_browser: bool = False
    allowed_domains: list[str] = field(default_factory=list)


async def detect_strategy(url: str) -> Strategy:
    """Probe a URL to determine the best extraction strategy."""
    parsed = urlparse(url)
    path_lower = parsed.path.lower()

    if path_lower.endswith(".pdf"):
        return Strategy.PDF

    if any(path_lower.endswith(ext) for ext in (".xml", ".rss", ".atom")):
        return Strategy.FEED

    if any(kw in path_lower for kw in ("/feed", "/rss", "/atom")):
        return Strategy.FEED

    if "sitemap" in path_lower:
        return Strategy.SITEMAP

    try:
        async with guarded_client(
            timeout=httpx.Timeout(15.0, connect=5.0),
            follow_redirects=True,
        ) as client:
            resp = await client.head(url)
            ct = resp.headers.get("content-type", "")

            if "application/pdf" in ct:
                return Strategy.PDF
            if any(t in ct for t in ("xml", "rss", "atom")):
                content_resp = await client.get(url)
                body_start = content_resp.text[:500].lower()
                if "<rss" in body_start or "<feed" in body_start or "<atom" in body_start:
                    return Strategy.FEED
                if "<sitemapindex" in body_start or "<urlset" in body_start:
                    return Strategy.SITEMAP
    except httpx.HTTPError:
        pass

    return Strategy.TRAFILATURA


async def _fetch_page(url: str) -> str | None:
    """Download a page through the ingestion policy (every redirect hop is checked).

    Replaces ``trafilatura.fetch_url``, whose own urllib3 client would follow
    redirects to internal hosts; trafilatura is still used for extraction.
    """
    try:
        async with guarded_client(timeout=httpx.Timeout(30.0, connect=10.0), follow_redirects=True) as client:
            async with client.stream("GET", url, headers={"User-Agent": "NexusBot/1.0"}) as resp:
                if resp.status_code >= 400:
                    logger.warning("fetch %s -> HTTP %d", url, resp.status_code)
                    return None
                body = bytearray()
                async for part in resp.aiter_bytes():
                    body.extend(part)
                    if len(body) > MAX_DOWNLOAD_SIZE:
                        logger.warning("fetch %s: larger than %d bytes, skipped", url, MAX_DOWNLOAD_SIZE)
                        return None
                return bytes(body).decode(resp.encoding or "utf-8", errors="replace")
    except BlockedDestinationError as exc:
        logger.warning("Skipping %s: %s", url, exc)
        return None
    except httpx.HTTPError as exc:
        logger.warning("fetch %s failed: %s", url, exc)
        return None


async def _landed_publicly(result: Any) -> bool:
    """For a crawl4ai result: did the browser end up somewhere the policy allows?"""
    final = getattr(result, "redirected_url", None) or getattr(result, "url", None)
    if not final:
        return True
    try:
        await check_url(final)
    except BlockedDestinationError as exc:
        logger.warning("Dropping crawled page %s: %s", final, exc)
        return False
    return True


async def _resolve_frameset_from_url(url: str) -> str | None:
    """Detect frameset wrappers from URL structure alone, before fetching.

    Catches patterns like ``index.html?page.html`` or ``frameset.html?topic=page.html``
    where the query string names the real content page.
    """
    parsed = urlparse(url)
    query = parsed.query

    # Pattern: index.html?some_page.html (bare filename as query string)
    if query and re.match(r'^[\w\-]+\.html?$', query):
        base = parsed.path.rsplit("/", 1)[0] if "/" in parsed.path else ""
        return f"{parsed.scheme}://{parsed.netloc}{base}/{query}"

    # Pattern: ?topic=some_page.html (query param pointing to an HTML file)
    if query and "=" in query:
        from urllib.parse import parse_qs
        params = parse_qs(query)
        for val_list in params.values():
            for val in val_list:
                if re.match(r'^[\w\-]+\.html?$', val):
                    base = parsed.path.rsplit("/", 1)[0] if "/" in parsed.path else ""
                    return f"{parsed.scheme}://{parsed.netloc}{base}/{val}"

    return None


async def _resolve_frameset(url: str, html: str) -> str | None:
    """If the HTML is a frameset/iframe wrapper, return the content frame URL."""
    parsed = urlparse(url)

    # Query string is an HTML filename (e.g. index.html?doc_cs_zalandoplain.html)
    query_topic = parsed.query
    if query_topic and re.match(r'^[\w\-]+\.html?$', query_topic):
        base = parsed.path.rsplit("/", 1)[0] if "/" in parsed.path else ""
        return f"{parsed.scheme}://{parsed.netloc}{base}/{query_topic}"

    # Look for a content iframe with a real src (skip template placeholders)
    for pattern in [
        r'<iframe[^>]*\b(?:name|id)\s*=\s*["\'](?:hm)?content["\'][^>]*\bsrc\s*=\s*["\']([^"\'<>%]+\.html?)["\']',
        r'<iframe[^>]*\bsrc\s*=\s*["\']([^"\'<>%]+\.html?)["\'][^>]*\b(?:name|id)\s*=\s*["\'](?:hm)?content["\']',
    ]:
        match = re.search(pattern, html, re.IGNORECASE)
        if match:
            src = match.group(1)
            if src.startswith(("http://", "https://")):
                return src
            from urllib.parse import urljoin
            return urljoin(url, src)

    return None


async def _extract_with_trafilatura(url: str) -> RawDocument | None:
    """Extract content from a static HTML page using trafilatura."""
    try:
        import trafilatura
    except ImportError:
        logger.error("trafilatura not installed — pip install trafilatura")
        return None

    try:
        # Resolve frameset/iframe wrappers before extraction
        resolved_url = await _resolve_frameset_from_url(url)
        if resolved_url and resolved_url != url:
            logger.info("Resolved frameset %s → %s", url, resolved_url)
            url = resolved_url

        downloaded = await _fetch_page(url)
        if not downloaded:
            logger.warning("trafilatura: failed to fetch %s", url)
            return None

        result = await asyncio.to_thread(
            trafilatura.extract,
            downloaded,
            output_format="txt",
            include_comments=False,
            include_tables=True,
            include_links=True,
            include_images=False,
            favor_recall=True,
        )
        if not result or len(result.strip()) < _MIN_CONTENT_LENGTH:
            frame_url = await _resolve_frameset(url, downloaded)
            if frame_url and frame_url != url:
                logger.info("Detected frameset at %s, trying frame content: %s", url, frame_url)
                return await _extract_with_trafilatura(frame_url)
            logger.warning("trafilatura: insufficient content from %s (%d chars)", url, len(result.strip()) if result else 0)
            return None

        metadata = await asyncio.to_thread(
            trafilatura.extract_metadata, downloaded
        )
        meta_dict: dict[str, Any] = {"engine": "trafilatura"}
        if metadata:
            if metadata.title:
                meta_dict["title"] = metadata.title
            if metadata.author:
                meta_dict["author"] = metadata.author
            if metadata.date:
                meta_dict["date"] = metadata.date
            if metadata.sitename:
                meta_dict["site_name"] = metadata.sitename
            if metadata.categories:
                meta_dict["categories"] = list(metadata.categories)
            if metadata.tags:
                meta_dict["tags"] = list(metadata.tags)

        return RawDocument(
            source_ref=url,
            content=result[:MAX_CONTENT_SIZE],
            metadata=meta_dict,
            updated_at=datetime.now(timezone.utc),
        )

    except Exception:
        logger.exception("trafilatura extraction failed for %s", url)
        return None


async def _extract_feed(url: str) -> AsyncIterator[RawDocument]:
    """Parse an RSS/ATOM feed and yield one document per entry."""
    try:
        import trafilatura
    except ImportError:
        logger.error("trafilatura not installed")
        return

    try:
        downloaded = await _fetch_page(url)
        if not downloaded:
            return

        from trafilatura.feeds import extract_feed_links
        feed_links = await asyncio.to_thread(extract_feed_links, downloaded, url)

        if not feed_links:
            logger.info("No feed entries found at %s", url)
            return

        for link in feed_links:
            doc = await _extract_with_trafilatura(link)
            if doc:
                doc.metadata["feed_url"] = url
                yield doc

    except Exception:
        logger.exception("Feed extraction failed for %s", url)


async def _extract_sitemap(url: str, max_pages: int = 50) -> AsyncIterator[RawDocument]:
    """Parse a sitemap and extract content from each URL."""
    try:
        import trafilatura
        from trafilatura.sitemaps import sitemap_search
    except ImportError:
        logger.error("trafilatura not installed")
        return

    try:
        links = await asyncio.to_thread(sitemap_search, url)
        if not links:
            logger.info("No sitemap URLs found at %s", url)
            return

        count = 0
        for link in links:
            if count >= max_pages:
                logger.info("Reached max_pages limit (%d) for sitemap %s", max_pages, url)
                break
            doc = await _extract_with_trafilatura(link)
            if doc:
                doc.metadata["sitemap_url"] = url
                yield doc
                count += 1

    except Exception:
        logger.exception("Sitemap extraction failed for %s", url)


async def _extract_with_crawl4ai(url: str) -> RawDocument | None:
    """Extract content from a JS-heavy page using crawl4ai's headless browser."""
    try:
        from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig, CacheMode
    except ImportError:
        logger.error("crawl4ai not installed — pip install crawl4ai")
        return None

    try:
        browser_config = BrowserConfig(headless=True, verbose=False)
        run_config = CrawlerRunConfig(cache_mode=CacheMode.BYPASS)

        async with AsyncWebCrawler(config=browser_config) as crawler:
            result = await crawler.arun(url=url, config=run_config)

            if not result.success:
                logger.warning("crawl4ai: failed to crawl %s — %s", url, result.error_message)
                return None
            if not await _landed_publicly(result):
                return None

            content = result.markdown.fit_markdown or result.markdown.raw_markdown or ""
            if not content or len(content.strip()) < 50:
                logger.warning("crawl4ai: insufficient content from %s", url)
                return None

            meta: dict[str, Any] = {"engine": "crawl4ai"}
            if result.metadata:
                if result.metadata.get("title"):
                    meta["title"] = result.metadata["title"]
                if result.metadata.get("description"):
                    meta["description"] = result.metadata["description"]

            return RawDocument(
                source_ref=url,
                content=content[:MAX_CONTENT_SIZE],
                metadata=meta,
                updated_at=datetime.now(timezone.utc),
            )

    except Exception:
        logger.exception("crawl4ai extraction failed for %s", url)
        return None


async def _extract_pdf(url: str) -> RawDocument | None:
    """Extract text from a PDF URL using crawl4ai."""
    try:
        from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig, CacheMode
    except ImportError:
        logger.error("crawl4ai not installed")
        return None

    try:
        browser_config = BrowserConfig(headless=True, verbose=False)
        run_config = CrawlerRunConfig(cache_mode=CacheMode.BYPASS)

        async with AsyncWebCrawler(config=browser_config) as crawler:
            result = await crawler.arun(url=url, config=run_config)

            if not result.success:
                logger.warning("crawl4ai: failed to extract PDF %s", url)
                return None
            if not await _landed_publicly(result):
                return None

            content = result.markdown.raw_markdown or ""
            if not content.strip():
                return None

            return RawDocument(
                source_ref=url,
                content=content[:MAX_CONTENT_SIZE],
                metadata={"engine": "crawl4ai", "type": "pdf"},
                updated_at=datetime.now(timezone.utc),
            )

    except Exception:
        logger.exception("PDF extraction failed for %s", url)
        return None


async def _deep_crawl(
    url: str, max_pages: int = 50, strategy: str = "bfs", allowed_domains: list[str] | None = None,
) -> AsyncIterator[RawDocument]:
    """Deep-crawl a site using crawl4ai's multi-page crawl."""
    try:
        from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig, CacheMode
    except ImportError:
        logger.error("crawl4ai not installed")
        return

    try:
        browser_config = BrowserConfig(headless=True, verbose=False)

        if strategy == "dfs":
            from crawl4ai.deep_crawling import DFSDeepCrawlStrategy
            crawl_strategy = DFSDeepCrawlStrategy(max_depth=3, max_pages=max_pages)
        else:
            from crawl4ai.deep_crawling import BFSDeepCrawlStrategy
            crawl_strategy = BFSDeepCrawlStrategy(max_depth=3, max_pages=max_pages)

        if allowed_domains:
            crawl_strategy.allowed_domains = allowed_domains

        run_config = CrawlerRunConfig(
            cache_mode=CacheMode.BYPASS,
            deep_crawl_strategy=crawl_strategy,
        )

        async with AsyncWebCrawler(config=browser_config) as crawler:
            results = await crawler.arun(url=url, config=run_config)

            if not isinstance(results, list):
                results = [results]

            count = 0
            for result in results:
                if count >= max_pages:
                    break
                if not result.success or not await _landed_publicly(result):
                    continue

                content = result.markdown.fit_markdown or result.markdown.raw_markdown or ""
                if not content or len(content.strip()) < 50:
                    continue

                meta: dict[str, Any] = {"engine": "crawl4ai", "crawl_root": url}
                if result.metadata and result.metadata.get("title"):
                    meta["title"] = result.metadata["title"]

                yield RawDocument(
                    source_ref=result.url,
                    content=content[:MAX_CONTENT_SIZE],
                    metadata=meta,
                    updated_at=datetime.now(timezone.utc),
                )
                count += 1

    except Exception:
        logger.exception("Deep crawl failed for %s", url)


async def ingest_url(
    url: str,
    config: CrawlConfig | None = None,
    force_strategy: Strategy | None = None,
) -> AsyncIterator[RawDocument]:
    """Ingest a URL using the best available strategy.

    Yields one or more RawDocument objects depending on the content type
    (a feed or sitemap yields multiple; a single page yields one).
    """
    cfg = config or CrawlConfig()
    # Refuse a blocked start URL loudly (the sync fails with the reason); links
    # discovered later are checked per fetch and skipped with a warning.
    await check_url(url)

    if cfg.deep_crawl and force_strategy is None:
        async for doc in _deep_crawl(
            url,
            max_pages=cfg.max_pages,
            strategy=cfg.crawl_strategy,
            allowed_domains=cfg.allowed_domains,
        ):
            yield doc
        return

    strategy = force_strategy or await detect_strategy(url)
    logger.info("Ingesting %s with strategy=%s", url, strategy.value)

    if strategy == Strategy.FEED:
        async for doc in _extract_feed(url):
            yield doc
        return

    if strategy == Strategy.SITEMAP:
        async for doc in _extract_sitemap(url, max_pages=cfg.max_pages):
            yield doc
        return

    if strategy == Strategy.PDF:
        doc = await _extract_pdf(url)
        if doc:
            yield doc
        return

    if strategy == Strategy.CRAWL4AI or cfg.force_browser:
        doc = await _extract_with_crawl4ai(url)
        if doc:
            yield doc
        return

    # Default: trafilatura for static HTML, fall back to crawl4ai
    doc = await _extract_with_trafilatura(url)
    if doc:
        yield doc
    else:
        logger.info("trafilatura returned nothing for %s, falling back to crawl4ai", url)
        doc = await _extract_with_crawl4ai(url)
        if doc:
            yield doc
