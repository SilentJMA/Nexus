"""Web ingestion: turn a URL into documents.

Every page is fetched with one guarded HTTP client (each redirect hop is
checked against the ingestion policy, the size is capped, one user agent).
What happens next is decided by what the server actually returned, not by how
the URL ends:

  HTML            -> trafilatura; reference = the final URL, or the page's
                     canonical link on the same host
  RSS / Atom      -> one document per entry
  sitemap         -> one document per listed page (nested and gzipped sitemaps too)
  PDF / Office    -> the same parsers as uploaded files
  plain text      -> as is

The headless browser (crawl4ai, optional) is used only for a page that
answered 200 with HTML but too little readable text, when a source asks for it
(``force_browser``), and for deep crawls. It is never used to "rescue" an error:
a 404 is not a page.

Outcomes are recorded in an ``IngestReport``: a URL that could not be fetched
for a reason that may pass (timeout, 5xx, 429, network) is a *failure*, and the
sync then keeps everything it already had for the source. A page that answers
404 or 410 is *gone*, which is a real deletion.
"""

from __future__ import annotations

import asyncio
import logging
import re
import tempfile
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, AsyncIterator
from urllib.parse import parse_qs, urljoin, urlsplit, urlunsplit

import httpx

from app.connectors.base import RawDocument
from app.ingest_policy import BlockedDestinationError, GuardedTransport, check_url

logger = logging.getLogger(__name__)

USER_AGENT = "NexusBot/1.0 (self-hosted knowledge base)"
MAX_CONTENT_SIZE = 500_000          # characters kept per document
MAX_DOWNLOAD_SIZE = 10_000_000      # bytes downloaded per URL
MAX_PAGES_LIMIT = 500               # whatever a source asks for
MAX_SITEMAPS = 50                   # sitemap files followed from one index
_MIN_CONTENT_LENGTH = 200           # below this a page is "no readable text"
_GONE = (404, 410)

_OFFICE_TYPES = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
}


class Strategy(str, Enum):
    """How a URL is read (shown by "Test connection")."""

    TRAFILATURA = "trafilatura"
    CRAWL4AI = "crawl4ai"
    FEED = "feed"
    SITEMAP = "sitemap"
    DEEP_CRAWL = "deep_crawl"
    PDF = "pdf"
    DOCUMENT = "document"
    TEXT = "text"


@dataclass
class CrawlConfig:
    """Per-source crawl configuration."""

    deep_crawl: bool = False
    max_pages: int = 50
    crawl_strategy: str = "bfs"
    force_browser: bool = False
    allowed_domains: list[str] = field(default_factory=list)

    @property
    def page_limit(self) -> int:
        try:
            wanted = int(self.max_pages)
        except (TypeError, ValueError):
            wanted = 50
        return max(1, min(wanted, MAX_PAGES_LIMIT))


@dataclass
class IngestReport:
    """What happened to each URL of a sync."""

    failures: list[tuple[str, str]] = field(default_factory=list)  # (url, reason) - may pass
    gone: list[str] = field(default_factory=list)                   # answered 404 / 410
    skipped: list[tuple[str, str]] = field(default_factory=list)    # (url, reason) - not indexable

    def fail(self, url: str, reason: str) -> None:
        logger.warning("Could not ingest %s: %s", url, reason)
        self.failures.append((url, reason))

    @property
    def complete(self) -> bool:
        return not self.failures

    def summary(self, limit: int = 5) -> str:
        """A message for the source, naming the URLs that failed."""
        if not self.failures:
            return ""
        shown = "; ".join(f"{url} ({reason})" for url, reason in self.failures[:limit])
        more = f"; and {len(self.failures) - limit} more" if len(self.failures) > limit else ""
        return (f"{len(self.failures)} URL(s) could not be read, so content indexed from them was kept: "
                f"{shown}{more}.")


class FetchFailed(Exception):
    def __init__(self, reason: str, *, gone: bool = False) -> None:
        super().__init__(reason)
        self.reason = reason
        self.gone = gone


@dataclass
class Fetched:
    url: str              # where the content came from, after redirects, normalised
    status: int
    content_type: str     # media type only, lower case
    body: bytes
    charset: str | None


# --------------------------------------------------------------------- URLs

def normalize_url(url: str) -> str:
    """One spelling per page: no #fragment, lower-case scheme and host, no default port."""
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    port = parts.port
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        host = f"{host}:{port}"
    if parts.username:
        host = f"{parts.username}@{host}"
    return urlunsplit((scheme, host, parts.path or "/", parts.query, ""))


def _same_host(a: str, b: str) -> bool:
    return (urlsplit(a).hostname or "").lower() == (urlsplit(b).hostname or "").lower()


# -------------------------------------------------------------------- fetch

def _make_transport() -> httpx.AsyncBaseTransport:
    """The network below the policy check (replaced in tests)."""
    from app.net import RetryingTransport

    return RetryingTransport()


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=GuardedTransport(_make_transport()),
        timeout=httpx.Timeout(30.0, connect=10.0),
        follow_redirects=True,
        max_redirects=10,
        headers={"User-Agent": USER_AGENT},
    )


async def fetch(url: str, client: httpx.AsyncClient | None = None) -> Fetched:
    """GET a URL through the ingestion policy.

    Raises ``BlockedDestinationError`` when the policy refuses a hop, and
    ``FetchFailed`` otherwise (``gone=True`` for 404 and 410).
    """
    own = client is None
    client = client or _client()
    try:
        async with client.stream("GET", url) as resp:
            if resp.status_code in _GONE:
                raise FetchFailed(f"HTTP {resp.status_code}", gone=True)
            if resp.status_code >= 400:
                raise FetchFailed(f"HTTP {resp.status_code}")
            body = bytearray()
            async for part in resp.aiter_bytes():
                body.extend(part)
                if len(body) > MAX_DOWNLOAD_SIZE:
                    raise FetchFailed(f"larger than {MAX_DOWNLOAD_SIZE // 1_000_000} MB")
            media = resp.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            return Fetched(normalize_url(str(resp.url)), resp.status_code, media, bytes(body), resp.charset_encoding)
    except httpx.TooManyRedirects:
        raise FetchFailed("too many redirects") from None
    except httpx.TimeoutException:
        raise FetchFailed("timed out") from None
    except httpx.HTTPError as exc:
        raise FetchFailed(f"could not connect ({type(exc).__name__})") from None
    finally:
        if own:
            await client.aclose()


def _gunzip(body: bytes) -> bytes:
    if body[:2] != b"\x1f\x8b":
        return body
    inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
    out = inflater.decompress(body, MAX_DOWNLOAD_SIZE)
    if inflater.unconsumed_tail:
        raise FetchFailed(f"unpacks to more than {MAX_DOWNLOAD_SIZE // 1_000_000} MB")
    return out


def _xml_root(body: bytes) -> Any | None:
    """Parse XML without entities, DTD fetching or huge trees; None if it is not XML."""
    from lxml import etree

    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False, recover=False)
    try:
        return etree.fromstring(body, parser)
    except etree.XMLSyntaxError:
        return None


def _local(tag: Any) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def kind_of(f: Fetched) -> str:
    """html | feed | sitemap | pdf | office | text | unsupported"""
    ct, path = f.content_type, urlsplit(f.url).path.lower()
    head = f.body[:512].lstrip().lower()
    if ct == "application/pdf" or f.body[:5] == b"%PDF-":
        return "pdf"
    if ct in _OFFICE_TYPES or (f.body[:2] == b"PK" and path.endswith((".docx", ".pptx", ".xlsx"))):
        return "office"
    if "html" in ct or head.startswith((b"<!doctype html", b"<html")):
        return "html"
    if "xml" in ct or "rss" in ct or "atom" in ct or head.startswith(b"<?xml") or f.body[:2] == b"\x1f\x8b":
        try:
            root = _xml_root(_gunzip(f.body))
        except FetchFailed:
            return "unsupported"
        name = _local(root.tag) if root is not None else ""
        if name in ("rss", "rdf", "feed"):
            return "feed"
        if name in ("urlset", "sitemapindex"):
            return "sitemap"
        return "unsupported"
    if ct in ("text/plain", "text/markdown", "text/x-markdown", "text/csv", "text/x-rst") or (
        ct == "" and _looks_like_text(f.body)
    ):
        return "text"
    return "unsupported"


def _looks_like_text(body: bytes) -> bool:
    sample = body[:2048]
    return bool(sample) and b"\x00" not in sample


def _decode(f: Fetched) -> str:
    if f.charset:
        try:
            return f.body.decode(f.charset, errors="replace")
        except LookupError:
            pass
    from trafilatura.utils import decode_file

    return decode_file(f.body)


# ------------------------------------------------------------------ readers

async def _resolve_frameset_from_url(url: str) -> str | None:
    """A frameset wrapper named in the URL itself (``index.html?page.html``, ``?topic=page.html``)."""
    parsed = urlsplit(url)
    query = parsed.query
    base = parsed.path.rsplit("/", 1)[0] if "/" in parsed.path else ""
    if query and re.match(r"^[\w\-]+\.html?$", query):
        return f"{parsed.scheme}://{parsed.netloc}{base}/{query}"
    if query and "=" in query:
        for values in parse_qs(query).values():
            for value in values:
                if re.match(r"^[\w\-]+\.html?$", value):
                    return f"{parsed.scheme}://{parsed.netloc}{base}/{value}"
    return None


async def _resolve_frameset(url: str, html: str) -> str | None:
    """If the HTML is a frameset or iframe wrapper, the URL of its content frame."""
    from_url = await _resolve_frameset_from_url(url)
    if from_url:
        return from_url
    for pattern in (
        r'<iframe[^>]*\b(?:name|id)\s*=\s*["\'](?:hm)?content["\'][^>]*\bsrc\s*=\s*["\']([^"\'<>%]+\.html?)["\']',
        r'<iframe[^>]*\bsrc\s*=\s*["\']([^"\'<>%]+\.html?)["\'][^>]*\b(?:name|id)\s*=\s*["\'](?:hm)?content["\']',
        r'<frame[^>]*\b(?:name|id)\s*=\s*["\'](?:main|content|body)["\'][^>]*\bsrc\s*=\s*["\']([^"\'<>%]+\.html?)["\']',
    ):
        match = re.search(pattern, html, re.IGNORECASE)
        if match:
            return urljoin(url, match.group(1))
    return None


_HEADING_TAG = re.compile(r"<h([1-6])\b[^>]*>(.*?)</h\1\s*>", re.IGNORECASE | re.DOTALL)
# Documentation generators (Help & Manual, RoboHelp, MadCap, Word exports)
# often set titles as styled paragraphs: <p class="p_Heading2">.
_STYLED_HEADING = re.compile(
    r"<(p|div)\b[^>]*\bclass\s*=\s*[\"'][^\"']*?heading[ _-]?([1-6])[^\"']*[\"'][^>]*>(.*?)</\1\s*>",
    re.IGNORECASE | re.DOTALL,
)


def _plain(fragment: str) -> str:
    import html as html_lib

    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def mark_headings(text: str, html: str) -> str:
    """Turn lines of extracted text that are the page's headings into ``#`` lines.

    The text extractor keeps a page's titles as plain lines and drops their
    level. Matching them against the headings in the HTML (real ``<hN>`` tags,
    and paragraphs styled as headings) gives the chunker the section path.
    """
    levels: dict[str, int] = {}
    for match in _HEADING_TAG.finditer(html):
        title = _plain(match.group(2))
        if title and len(title) <= 150:
            levels.setdefault(title.casefold(), int(match.group(1)))
    for match in _STYLED_HEADING.finditer(html):
        title = _plain(match.group(3))
        if title and len(title) <= 150:
            levels.setdefault(title.casefold(), int(match.group(2)))
    if not levels:
        return text
    lines = []
    for line in text.split("\n"):
        key = re.sub(r"\s+", " ", line).strip().casefold()
        level = levels.get(key)
        if level and not line.lstrip().startswith("#"):
            lines.append("")
            lines.append("#" * level + " " + line.strip())
            lines.append("")
        else:
            lines.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip("\n")


_CANONICAL = re.compile(
    r"<link\b(?=[^>]*\brel\s*=\s*[\"']?canonical\b)[^>]*\bhref\s*=\s*[\"']?([^\"'\s>]+)", re.IGNORECASE)


def _canonical_link(html: str, base: str) -> str | None:
    """The page's own <link rel="canonical">, resolved against its address."""
    head = html[: html.lower().find("</head>")] if "</head>" in html.lower() else html[:20_000]
    match = _CANONICAL.search(head)
    return urljoin(base, match.group(1).strip()) if match else None


async def _read_html(f: Fetched, client: httpx.AsyncClient, *, frames: int = 2) -> RawDocument | None:
    """The readable text of an HTML page; None when there is too little of it."""
    import trafilatura

    html = _decode(f)
    text = await asyncio.to_thread(
        trafilatura.extract, html, output_format="txt", include_comments=False, include_tables=True,
        include_links=True, include_images=False, favor_recall=True, url=f.url,
    )
    if not text or len(text.strip()) < _MIN_CONTENT_LENGTH:
        frame_url = await _resolve_frameset(f.url, html) if frames else None
        if frame_url and normalize_url(frame_url) != f.url:
            logger.info("Frameset at %s; reading its content frame %s", f.url, frame_url)
            frame = await fetch(frame_url, client)
            if kind_of(frame) == "html":
                return await _read_html(frame, client, frames=frames - 1)
        return None

    text = mark_headings(text, html)
    meta = await asyncio.to_thread(trafilatura.extract_metadata, html, default_url=f.url)
    title = (getattr(meta, "title", None) or "").strip() if meta else ""
    if title and not re.search(r"^# ", text, re.MULTILINE):
        # The page title is the root of every chunk's heading path, so a chunk
        # retrieved on its own still says which page it is from.
        text = f"# {title}\n\n{text}"
    ref = f.url
    info: dict[str, Any] = {"engine": "trafilatura", "content_type": f.content_type or "text/html"}
    if meta:
        canonical = _canonical_link(html, f.url)
        if canonical and canonical.startswith(("http://", "https://")) and _same_host(canonical, f.url):
            ref = normalize_url(canonical)
        for key in ("title", "author", "date", "sitename"):
            value = getattr(meta, key, None)
            if value:
                info["site_name" if key == "sitename" else key] = value
        for key in ("categories", "tags"):
            value = getattr(meta, key, None)
            if value:
                info[key] = list(value)
    return RawDocument(source_ref=ref, content=text[:MAX_CONTENT_SIZE], metadata=info,
                       updated_at=datetime.now(timezone.utc))


async def _read_file(f: Fetched) -> RawDocument | None:
    """A PDF or Office file, with the parsers used for uploads."""
    from app.ingest.document_parser import DocumentParser

    if kind_of(f) == "pdf":
        suffix = ".pdf"
    else:
        suffix = _OFFICE_TYPES.get(f.content_type) or Path(urlsplit(f.url).path).suffix.lower()

    def parse() -> str:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / f"download{suffix}"
            path.write_bytes(f.body)
            return DocumentParser(enable_ocr=False).parse(path).text

    try:
        text = await asyncio.to_thread(parse)
    except Exception as exc:
        raise FetchFailed(f"could not read the {suffix.lstrip('.').upper()} file ({type(exc).__name__})") from None
    if not text.strip():
        return None
    title = Path(urlsplit(f.url).path).name or f.url
    return RawDocument(source_ref=f.url, content=text[:MAX_CONTENT_SIZE],
                       metadata={"engine": "document", "type": suffix.lstrip("."), "title": title,
                                 "content_type": f.content_type},
                       updated_at=datetime.now(timezone.utc))


def _read_text(f: Fetched) -> RawDocument | None:
    text = _decode(f)
    if not text.strip():
        return None
    return RawDocument(source_ref=f.url, content=text[:MAX_CONTENT_SIZE],
                       metadata={"engine": "text", "content_type": f.content_type,
                                 "title": Path(urlsplit(f.url).path).name or f.url},
                       updated_at=datetime.now(timezone.utc))


def feed_links(f: Fetched) -> list[str]:
    """Entry links of an RSS or Atom feed, in order."""
    root = _xml_root(_gunzip(f.body))
    links: list[str] = []
    if root is None:
        return links
    for element in root.iter():
        name = _local(element.tag)
        if name == "item":  # RSS 1.0 and 2.0
            for child in element:
                if _local(child.tag) == "link" and (child.text or "").strip():
                    links.append(child.text.strip())
                    break
        elif name == "entry":  # Atom
            chosen = None
            for child in element:
                if _local(child.tag) == "link" and child.get("href"):
                    if child.get("rel", "alternate") == "alternate":
                        chosen = child.get("href")
                        break
                    chosen = chosen or child.get("href")
            if chosen:
                links.append(chosen)
    seen: set[str] = set()
    return [link for link in (urljoin(f.url, l) for l in links) if not (link in seen or seen.add(link))]


async def sitemap_links(f: Fetched, client: httpx.AsyncClient, limit: int, report: IngestReport) -> list[str]:
    """Page URLs listed by a sitemap, following sitemap indexes, up to ``limit``."""
    pages: list[str] = []
    queue: list[Fetched] = [f]
    followed = 1
    while queue and len(pages) < limit:
        current = queue.pop(0)
        root = _xml_root(_gunzip(current.body))
        if root is None:
            report.fail(current.url, "the sitemap is not valid XML")
            continue
        is_index = _local(root.tag) == "sitemapindex"
        for element in root.iter():
            if _local(element.tag) != "loc" or not (element.text or "").strip():
                continue
            loc = urljoin(current.url, element.text.strip())
            if not is_index:
                pages.append(loc)
                if len(pages) >= limit:
                    break
            elif followed < MAX_SITEMAPS:
                followed += 1
                try:
                    queue.append(await fetch(loc, client))
                except BlockedDestinationError as exc:
                    report.skipped.append((loc, str(exc)))
                except FetchFailed as exc:
                    if exc.gone:
                        report.gone.append(loc)
                    else:
                        report.fail(loc, exc.reason)
    return pages


# ------------------------------------------------------------------ browser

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


def _browser_available() -> bool:
    import importlib.util

    try:
        return importlib.util.find_spec("crawl4ai") is not None
    except (ImportError, ValueError):
        return False


async def _read_with_browser(url: str) -> RawDocument:
    """Render a page in the headless browser. Raises ``FetchFailed`` when it cannot."""
    if not _browser_available():
        raise FetchFailed("the page needs a browser to render, and crawl4ai is not installed")
    from crawl4ai import AsyncWebCrawler, BrowserConfig, CacheMode, CrawlerRunConfig

    try:
        async with AsyncWebCrawler(config=BrowserConfig(headless=True, verbose=False, user_agent=USER_AGENT)) as crawler:
            # Framed documentation sites keep their content in an iframe.
            result = await crawler.arun(url=url, config=CrawlerRunConfig(cache_mode=CacheMode.BYPASS, process_iframes=True))
    except Exception as exc:
        raise FetchFailed(f"the browser failed ({type(exc).__name__})") from None
    status = getattr(result, "status_code", None) or 0
    if status in _GONE:
        raise FetchFailed(f"HTTP {status}", gone=True)
    if status >= 400:
        raise FetchFailed(f"HTTP {status}")
    if not result.success:
        raise FetchFailed(f"the browser could not load it ({result.error_message or 'no reason given'})")
    if not await _landed_publicly(result):
        raise BlockedDestinationError(f"{url} redirected to an address sources may not reach")
    content = result.markdown.fit_markdown or result.markdown.raw_markdown or ""
    if len(content.strip()) < 50:
        raise FetchFailed("no readable text, even after rendering the page")
    meta: dict[str, Any] = {"engine": "crawl4ai"}
    for key in ("title", "description"):
        if result.metadata and result.metadata.get(key):
            meta[key] = result.metadata[key]
    final = getattr(result, "redirected_url", None) or url
    return RawDocument(source_ref=normalize_url(final), content=content[:MAX_CONTENT_SIZE], metadata=meta,
                       updated_at=datetime.now(timezone.utc))


async def _deep_crawl(url: str, cfg: CrawlConfig, report: IngestReport) -> AsyncIterator[RawDocument]:
    """Crawl a site from ``url`` with the headless browser."""
    if not _browser_available():
        report.fail(url, "deep crawling needs crawl4ai, which is not installed")
        return
    from crawl4ai import AsyncWebCrawler, BrowserConfig, CacheMode, CrawlerRunConfig
    from crawl4ai.deep_crawling import BFSDeepCrawlStrategy, DFSDeepCrawlStrategy
    from crawl4ai.deep_crawling.filters import DomainFilter, FilterChain

    limit = cfg.page_limit
    kwargs: dict[str, Any] = {"max_depth": 3, "max_pages": limit}
    if cfg.allowed_domains:
        kwargs["filter_chain"] = FilterChain([DomainFilter(allowed_domains=list(cfg.allowed_domains))])
    strategy_cls = DFSDeepCrawlStrategy if cfg.crawl_strategy == "dfs" else BFSDeepCrawlStrategy
    run_config = CrawlerRunConfig(cache_mode=CacheMode.BYPASS, process_iframes=True,
                                  deep_crawl_strategy=strategy_cls(**kwargs))
    try:
        async with AsyncWebCrawler(config=BrowserConfig(headless=True, verbose=False, user_agent=USER_AGENT)) as crawler:
            results = await crawler.arun(url=url, config=run_config)
    except Exception as exc:
        logger.exception("Deep crawl of %s failed", url)
        report.fail(url, f"the crawl failed ({type(exc).__name__})")
        return
    results = results if isinstance(results, list) else [results]
    yielded = 0
    for result in results:
        if yielded >= limit:
            break
        page = getattr(result, "url", url)
        status = getattr(result, "status_code", None) or 0
        if status in _GONE:
            report.gone.append(page)
            continue
        if not result.success or status >= 400:
            report.fail(page, f"HTTP {status}" if status >= 400 else (result.error_message or "could not be loaded"))
            continue
        if not await _landed_publicly(result):
            report.skipped.append((page, "redirected to an address sources may not reach"))
            continue
        content = result.markdown.fit_markdown or result.markdown.raw_markdown or ""
        if len(content.strip()) < 50:
            report.skipped.append((page, "no readable text"))
            continue
        meta: dict[str, Any] = {"engine": "crawl4ai", "crawl_root": url}
        if result.metadata and result.metadata.get("title"):
            meta["title"] = result.metadata["title"]
        yield RawDocument(source_ref=normalize_url(page), content=content[:MAX_CONTENT_SIZE], metadata=meta,
                          updated_at=datetime.now(timezone.utc))
        yielded += 1


# ---------------------------------------------------------------- dispatch

async def _read(f: Fetched, client: httpx.AsyncClient) -> RawDocument | None:
    """A single fetched page or file as a document; None when it has no usable text."""
    kind = kind_of(f)
    if kind == "html":
        return await _read_html(f, client)
    if kind in ("pdf", "office"):
        return await _read_file(f)
    if kind == "text":
        return _read_text(f)
    return None


async def _children(urls: list[str], client: httpx.AsyncClient, report: IngestReport,
                    tag: dict[str, Any]) -> AsyncIterator[RawDocument]:
    """The pages a feed or sitemap points at."""
    for link in urls:
        try:
            child = await fetch(link, client)
            doc = await _read(child, client)
        except BlockedDestinationError as exc:
            report.skipped.append((link, str(exc)))
            continue
        except FetchFailed as exc:
            if exc.gone:
                report.gone.append(link)
            else:
                report.fail(link, exc.reason)
            continue
        if doc is None:
            report.skipped.append((link, "no readable text"))
            continue
        doc.metadata.update(tag)
        yield doc


async def ingest_url(
    url: str,
    config: CrawlConfig | None = None,
    report: IngestReport | None = None,
) -> AsyncIterator[RawDocument]:
    """Every document reachable from one configured URL.

    A start URL the policy refuses raises ``BlockedDestinationError`` (the
    sync fails with the reason). Anything else that goes wrong is recorded in
    ``report`` instead of raised, so the other URLs of the source still sync.
    """
    cfg = config or CrawlConfig()
    report = report if report is not None else IngestReport()
    await check_url(url)

    if cfg.deep_crawl:
        async for doc in _deep_crawl(url, cfg, report):
            yield doc
        return

    async with _client() as client:
        try:
            if cfg.force_browser:
                doc = await _read_with_browser(url)
                yield doc
                return

            start = await fetch(url, client)
            kind = kind_of(start)
            logger.info("Ingesting %s as %s", url, kind)
            if kind == "feed":
                async for doc in _children(feed_links(start)[: cfg.page_limit], client, report, {"feed_url": url}):
                    yield doc
                return
            if kind == "sitemap":
                pages = await sitemap_links(start, client, cfg.page_limit, report)
                async for doc in _children(pages, client, report, {"sitemap_url": url}):
                    yield doc
                return
            if kind == "unsupported":
                report.fail(url, f"cannot read content of type {start.content_type or 'unknown'}")
                return

            doc = await _read(start, client)
            if doc is None and kind == "html" and _browser_available():
                logger.info("Little readable text at %s; rendering it in the browser", url)
                doc = await _read_with_browser(start.url)
            if doc is None:
                report.fail(url, "no readable text (the page may need JavaScript or a login)")
                return
            yield doc
        except BlockedDestinationError:
            raise
        except FetchFailed as exc:
            # A start URL that answers 404 is a configuration problem the
            # person should see, not a silent deletion.
            report.fail(url, exc.reason)
        except Exception as exc:
            logger.exception("Ingesting %s failed", url)
            report.fail(url, f"unexpected error ({type(exc).__name__})")


async def detect_strategy(url: str) -> Strategy:
    """How ``url`` would be read (used by "Test connection")."""
    try:
        kind = kind_of(await fetch(url))
    except (FetchFailed, BlockedDestinationError):
        return Strategy.TRAFILATURA
    return {
        "feed": Strategy.FEED, "sitemap": Strategy.SITEMAP, "pdf": Strategy.PDF,
        "office": Strategy.DOCUMENT, "text": Strategy.TEXT,
    }.get(kind, Strategy.TRAFILATURA)
