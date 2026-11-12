"""URL ingestion against fake sites: what is read, what is refused, what is kept.

Every remote server here is an ``httpx.MockTransport``; nothing leaves the machine.
"""

from __future__ import annotations

import gzip
import io
import json
import uuid
from typing import Callable

import httpx
import pytest
from sqlalchemy import text

from app.connectors import web_pipeline as wp
from app.connectors.web_pipeline import CrawlConfig, IngestReport, ingest_url, normalize_url
from app.ingest_policy import BlockedDestinationError

Handler = Callable[[httpx.Request], httpx.Response]

ARTICLE = "<p>" + "Deployments go through the release train every Tuesday. " * 12 + "</p>"


def page(title: str, body: str = ARTICLE, canonical: str | None = None) -> str:
    link = f'<link rel="canonical" href="{canonical}">' if canonical else ""
    return f"<!doctype html><html><head><title>{title}</title>{link}</head><body><article><h1>{title}</h1>{body}</article></body></html>"


def html(body: str, status: int = 200, **headers: str) -> httpx.Response:
    return httpx.Response(status, text=body, headers={"content-type": "text/html; charset=utf-8", **headers})


@pytest.fixture
def site(monkeypatch):
    """Install a fake internet; returns the list of requests made."""
    seen: list[httpx.Request] = []
    routes: dict[str, Handler] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        url = str(request.url)
        for prefix, route in routes.items():
            if url.startswith(prefix):
                return route(request)
        return httpx.Response(404, text="not found")

    monkeypatch.setattr(wp, "_make_transport", lambda: httpx.MockTransport(handler))
    monkeypatch.setattr(wp, "_browser_available", lambda: False)
    seen_routes = type("Site", (), {"routes": routes, "requests": seen})
    return seen_routes


async def collect(url: str, cfg: CrawlConfig | None = None) -> tuple[list, IngestReport]:
    report = IngestReport()
    docs = [doc async for doc in ingest_url(url, cfg, report)]
    return docs, report


# ------------------------------------------------------------------ basics

def test_one_spelling_per_page() -> None:
    assert normalize_url("HTTPS://Docs.Acme.TEST:443/guide/#install") == "https://docs.acme.test/guide/"
    assert normalize_url("http://docs.acme.test") == "http://docs.acme.test/"
    assert normalize_url("http://docs.acme.test:8080/a?b=1#c") == "http://docs.acme.test:8080/a?b=1"
    assert CrawlConfig(max_pages=10_000).page_limit == wp.MAX_PAGES_LIMIT
    assert CrawlConfig(max_pages=0).page_limit == 1 and CrawlConfig(max_pages="x").page_limit == 50


async def test_html_page_is_stored_under_its_final_and_canonical_address(site) -> None:
    site.routes["https://docs.acme.test/old"] = lambda r: httpx.Response(301, headers={"location": "https://docs.acme.test/guide/"})
    site.routes["https://docs.acme.test/guide/"] = lambda r: html(page("Release guide", canonical="https://docs.acme.test/guide/"))
    site.routes["https://docs.acme.test/print"] = lambda r: html(page("Release guide", canonical="/guide/"))

    refs = set()
    for url in ("https://docs.acme.test/old", "https://docs.acme.test/guide/#steps", "https://docs.acme.test/print?x=1"):
        docs, report = await collect(url)
        assert report.complete and len(docs) == 1
        refs.add(docs[0].source_ref)
        assert docs[0].metadata["title"] == "Release guide" and "release train" in docs[0].content
    assert refs == {"https://docs.acme.test/guide/"}
    assert all(r.headers["user-agent"].startswith("NexusBot/") for r in site.requests)


async def test_a_canonical_link_to_another_site_is_ignored(site) -> None:
    site.routes["https://docs.acme.test/a"] = lambda r: html(page("A", canonical="https://elsewhere.test/a"))
    docs, _ = await collect("https://docs.acme.test/a")
    assert docs[0].source_ref == "https://docs.acme.test/a"


async def test_charset_declared_only_in_the_page_is_honoured(site) -> None:
    body = page("Café", body="<p>" + "Le café est prêt à huit heures pour l'équipe. " * 10 + "</p>")
    body = body.replace("<head>", '<head><meta charset="iso-8859-1">')
    site.routes["https://docs.acme.test/fr"] = lambda r: httpx.Response(
        200, content=body.encode("iso-8859-1"), headers={"content-type": "text/html"})
    docs, _ = await collect("https://docs.acme.test/fr")
    assert "café est prêt" in docs[0].content


# ------------------------------------------------- errors are not documents

@pytest.mark.parametrize("status", [404, 410, 401, 403, 500, 503, 429])
async def test_an_error_page_is_never_indexed(site, monkeypatch, status) -> None:
    rendered: list[str] = []

    async def browser(url):
        rendered.append(url)
        raise AssertionError("an error page must not be rendered")

    monkeypatch.setattr(wp, "_browser_available", lambda: True)
    monkeypatch.setattr(wp, "_read_with_browser", browser)
    site.routes["https://docs.acme.test/x"] = lambda r: html(page("Oops", "<p>Something went wrong</p>" * 40), status=status)
    docs, report = await collect("https://docs.acme.test/x")
    assert docs == [] and rendered == []
    assert report.failures == [("https://docs.acme.test/x", f"HTTP {status}")]


async def test_timeouts_and_oversized_downloads_are_failures(site, monkeypatch) -> None:
    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    site.routes["https://docs.acme.test/slow"] = slow
    site.routes["https://docs.acme.test/huge"] = lambda r: httpx.Response(200, content=b"a" * 2048, headers={"content-type": "text/plain"})
    monkeypatch.setattr(wp, "MAX_DOWNLOAD_SIZE", 1024)
    _, slow_report = await collect("https://docs.acme.test/slow")
    _, huge_report = await collect("https://docs.acme.test/huge")
    assert slow_report.failures[0][1] == "timed out"
    assert "larger than" in huge_report.failures[0][1]


async def test_too_little_text_uses_the_browser_only_for_a_real_page(site, monkeypatch) -> None:
    async def browser(url):
        return wp.RawDocument(source_ref=url, content="Rendered by the browser " * 10, metadata={"engine": "crawl4ai"})

    site.routes["https://app.acme.test/"] = lambda r: html('<html><body><div id="root"></div></body></html>')
    without, report = await collect("https://app.acme.test/")
    assert without == [] and "no readable text" in report.failures[0][1]

    monkeypatch.setattr(wp, "_browser_available", lambda: True)
    monkeypatch.setattr(wp, "_read_with_browser", browser)
    with_browser, report = await collect("https://app.acme.test/")
    assert report.complete and with_browser[0].metadata["engine"] == "crawl4ai"


async def test_a_blocked_start_address_stops_the_sync(site) -> None:
    with pytest.raises(BlockedDestinationError):
        await collect("http://169.254.169.254/latest/meta-data/")
    with pytest.raises(BlockedDestinationError):
        await collect("file:///etc/passwd")


async def test_unreadable_content_is_reported(site) -> None:
    site.routes["https://cdn.acme.test/logo.png"] = lambda r: httpx.Response(200, content=b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, headers={"content-type": "image/png"})
    docs, report = await collect("https://cdn.acme.test/logo.png")
    assert docs == [] and "image/png" in report.failures[0][1]


# ------------------------------------------------------ feeds and sitemaps

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>News</title>
<item><title>One</title><link>https://blog.acme.test/one</link></item>
<item><title>Two</title><link>https://blog.acme.test/two</link></item>
<item><title>Gone</title><link>https://blog.acme.test/gone</link></item>
<item><title>Down</title><link>https://blog.acme.test/down</link></item>
</channel></rss>"""

ATOM = """<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom"><title>T</title>
<entry><title>One</title><link rel="self" href="https://blog.acme.test/api/one"/><link rel="alternate" href="/one"/></entry>
<entry><title>Two</title><link href="https://blog.acme.test/two"/></entry></feed>"""


def blog(site) -> None:
    site.routes["https://blog.acme.test/one"] = lambda r: html(page("One"))
    site.routes["https://blog.acme.test/two"] = lambda r: html(page("Two"))
    site.routes["https://blog.acme.test/down"] = lambda r: html("busy", status=503)


@pytest.mark.parametrize("content_type", ["application/rss+xml", "text/xml", "application/octet-stream"])
async def test_rss_feed_entries_become_documents(site, content_type) -> None:
    blog(site)
    site.routes["https://blog.acme.test/feed.xml"] = lambda r: httpx.Response(200, text=RSS, headers={"content-type": content_type})
    docs, report = await collect("https://blog.acme.test/feed.xml")
    assert [d.source_ref for d in docs] == ["https://blog.acme.test/one", "https://blog.acme.test/two"]
    assert all(d.metadata["feed_url"] == "https://blog.acme.test/feed.xml" for d in docs)
    assert report.gone == ["https://blog.acme.test/gone"]
    assert report.failures == [("https://blog.acme.test/down", "HTTP 503")] and not report.complete


async def test_atom_feed_prefers_the_alternate_link_and_respects_the_page_limit(site) -> None:
    blog(site)
    site.routes["https://blog.acme.test/atom"] = lambda r: httpx.Response(200, text=ATOM, headers={"content-type": "application/atom+xml"})
    docs, report = await collect("https://blog.acme.test/atom", CrawlConfig(max_pages=1))
    assert [d.source_ref for d in docs] == ["https://blog.acme.test/one"] and report.complete


async def test_sitemap_index_with_gzipped_child(site) -> None:
    blog(site)
    child = gzip.compress(b'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                          b"<url><loc>https://blog.acme.test/one</loc></url><url><loc>https://blog.acme.test/two</loc></url>"
                          b"<url><loc>http://10.0.0.5/admin</loc></url></urlset>")
    index = ('<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
             "<sitemap><loc>https://blog.acme.test/pages.xml.gz</loc></sitemap>"
             "<sitemap><loc>https://blog.acme.test/missing.xml</loc></sitemap></sitemapindex>")
    site.routes["https://blog.acme.test/sitemap.xml"] = lambda r: httpx.Response(200, text=index, headers={"content-type": "application/xml"})
    site.routes["https://blog.acme.test/pages.xml.gz"] = lambda r: httpx.Response(200, content=child, headers={"content-type": "application/x-gzip"})

    docs, report = await collect("https://blog.acme.test/sitemap.xml")
    assert [d.source_ref for d in docs] == ["https://blog.acme.test/one", "https://blog.acme.test/two"]
    assert report.gone == ["https://blog.acme.test/missing.xml"] and report.complete
    # The internal address listed in the sitemap was refused, not fetched.
    assert [u for u, _ in report.skipped] == ["http://10.0.0.5/admin"]
    assert not any("10.0.0.5" in str(r.url) for r in site.requests)


async def test_xml_entities_are_not_expanded(site) -> None:
    bomb = ('<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;">]>'
            "<rss><channel><item><link>&lol2;</link></item></channel></rss>")
    site.routes["https://blog.acme.test/bomb.xml"] = lambda r: httpx.Response(200, text=bomb, headers={"content-type": "text/xml"})
    docs, report = await collect("https://blog.acme.test/bomb.xml")
    assert docs == [] and not any("lollol" in str(r.url) for r in site.requests)


# ------------------------------------------------------- files by address

def _pdf(text_: str) -> bytes:
    """A minimal one-page PDF with real text, offsets computed."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text_}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for number, body in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % number + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        out.write(b"%010d 00000 n \n" % offset)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref))
    return out.getvalue()


async def test_pdf_by_address_is_read_without_a_browser(site) -> None:
    site.routes["https://files.acme.test/handbook"] = lambda r: httpx.Response(
        200, content=_pdf("Holiday requests go to your manager"), headers={"content-type": "application/octet-stream"})
    docs, report = await collect("https://files.acme.test/handbook")
    assert report.complete and docs[0].metadata["type"] == "pdf"
    assert "Holiday requests go to your manager" in docs[0].content


async def test_word_document_by_address(site) -> None:
    from docx import Document

    buffer = io.BytesIO()
    document = Document()
    document.add_paragraph("Expense claims are due by the fifth of each month.")
    document.save(buffer)
    site.routes["https://files.acme.test/policy.docx"] = lambda r: httpx.Response(200, content=buffer.getvalue(), headers={
        "content-type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"})
    docs, _ = await collect("https://files.acme.test/policy.docx")
    assert "Expense claims are due" in docs[0].content and docs[0].metadata["type"] == "docx"


async def test_plain_text_and_markdown(site) -> None:
    site.routes["https://raw.acme.test/README.md"] = lambda r: httpx.Response(200, text="# Runbook\n\nRestart the worker.", headers={"content-type": "text/markdown"})
    docs, _ = await collect("https://raw.acme.test/README.md")
    assert docs[0].content.startswith("# Runbook")


# ------------------------------------------------------------ the sync step

class _Embedder:
    async def embed(self, texts, **kwargs):
        from app.models.schema import CustomEmbedding

        dim = CustomEmbedding.__table__.c.embedding.type.dim
        return [[1.0] + [0.0] * (dim - 1) for _ in texts]


async def test_a_url_that_fails_keeps_what_was_indexed_from_it(client, engine, site, monkeypatch) -> None:
    """The bug this replaces: one site timing out deleted that site's documents."""
    from app.models.schema import CustomEmbedding
    from app.providers.registry import ProviderRegistry

    scheduler = client._transport.app.state.scheduler
    monkeypatch.setattr(ProviderRegistry, "get_embed_provider", lambda self: _Embedder())
    monkeypatch.setattr("app.providers.registry.capability_problem", lambda *a, **k: None)
    saved = scheduler.sync_config
    scheduler.sync_config = client._transport.app.state.settings.sync.model_copy(update={"reconcile_every_n_syncs": 0})

    up = {"b": True}
    site.routes["https://a.acme.test/"] = lambda r: html(page("Alpha"))
    site.routes["https://b.acme.test/"] = lambda r: html(page("Bravo")) if up["b"] else html("down", status=503)

    source_id = uuid.uuid4()
    dim = CustomEmbedding.__table__.c.embedding.type.dim
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO data_sources (id, name, type, config) VALUES (:id, 'Sites', 'custom', CAST(:c AS jsonb))"),
            {"id": source_id, "c": json.dumps({"urls": ["https://a.acme.test/", "https://b.acme.test/"]})},
        )

    async def refs() -> set[str]:
        async with engine.connect() as conn:
            rows = await conn.execute(text("SELECT source_ref FROM custom_embeddings WHERE source_id = :s"), {"s": source_id})
            return {r[0] for r in rows}

    async def state() -> dict:
        async with engine.connect() as conn:
            return dict((await conn.execute(text(
                "SELECT sync_status, last_error FROM data_sources WHERE id = :s"), {"s": source_id})).mappings().one())

    try:
        await scheduler._sync_source(source_id, "custom", trigger="manual")
        assert await refs() == {"https://a.acme.test/", "https://b.acme.test/"}
        assert (await state())["sync_status"] == "idle"

        # Bravo is down: its content stays, and the source says why.
        up["b"] = False
        async with engine.begin() as conn:  # a page that no longer exists under Alpha
            await conn.execute(
                text("INSERT INTO custom_embeddings (id, source_id, source_ref, embedding, content) "
                     "VALUES (:id, :s, 'https://a.acme.test/removed', CAST(:v AS vector), 'old')"),
                {"id": uuid.uuid4(), "s": source_id, "v": "[" + ",".join(["1"] + ["0"] * (dim - 1)) + "]"},
            )
        await scheduler._sync_source(source_id, "custom", trigger="manual")
        assert "https://b.acme.test/" in await refs()
        assert "https://a.acme.test/removed" in await refs()  # nothing removed on an incomplete read
        current = await state()
        assert current["sync_status"] == "error"
        assert "https://b.acme.test/ (HTTP 503)" in current["last_error"] and "kept" in current["last_error"]

        # Back up: a complete read removes what is really gone, and the error clears.
        up["b"] = True
        await scheduler._sync_source(source_id, "custom", trigger="manual")
        assert await refs() == {"https://a.acme.test/", "https://b.acme.test/"}
        assert await state() == {"sync_status": "idle", "last_error": None}
    finally:
        scheduler.sync_config = saved
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM custom_embeddings WHERE source_id = :s"), {"s": source_id})
            await conn.execute(text("DELETE FROM data_sources WHERE id = :s"), {"s": source_id})


# ------------------------------------------- help-site pages (Help & Manual style)

HELP_TOPIC = """<!doctype html><html><head><title>CHANNEL SHEET: OTTO MARKET</title></head><body>
<p class="crumbs">Marketplaces &gt; OTTO Market</p>
<p class="p_Heading2"><span class="f_Heading2">SPECIAL REQUIREMENTS</span></p>
<p class="p_Normal">""" + "Return labels must name the carrier assigned to the warehouse in the dashboard. " * 14 + """</p>
<p class="p_Heading2"><span class="f_Heading2">DATA EXCHANGE TIMES</span></p>
<table><tr><td><b>DATA</b></td><td><b>TIME/FREQUENCY</b></td></tr>
<tr><td>Catalogue (Delta)</td><td>Daily at noon and 6 p.m.</td></tr>
<tr><td>Stock (Full)</td><td>Daily at 7 a.m. and 7 p.m.</td></tr>
<tr><td>Retrieve and import orders</td><td>Hourly at minute 20 and 50</td></tr></table>
</body></html>"""

FRAMESET = """<!doctype html><html><head><title>Help Center</title></head><body>
<div id="menu">Menu Home Search</div><iframe name="hmcontent" id="hmcontent" src="index-blank.html"></iframe></body></html>"""


async def test_styled_headings_and_the_page_title_reach_every_chunk(site) -> None:
    from app.connectors.chunking import chunk_markdown

    site.routes["https://help.acme.test/index.html"] = lambda r: html(FRAMESET)
    site.routes["https://help.acme.test/doc_otto.html"] = lambda r: html(HELP_TOPIC)
    docs, report = await collect("https://help.acme.test/index.html?doc_otto.html")
    assert report.complete and docs[0].source_ref == "https://help.acme.test/doc_otto.html"
    text_ = docs[0].content
    assert text_.startswith("# CHANNEL SHEET: OTTO MARKET")
    assert "## SPECIAL REQUIREMENTS" in text_ and "## DATA EXCHANGE TIMES" in text_

    chunks = chunk_markdown(text_, size=900)
    timings = [c for c in chunks if "Catalogue (Delta)" in c]
    # The table is its own chunk, under the page and its section - not glued
    # onto the end of the previous section.
    assert len(timings) == 1
    assert timings[0].startswith("CHANNEL SHEET: OTTO MARKET > DATA EXCHANGE TIMES")
    assert "Return labels" not in timings[0]


def test_mark_headings_uses_real_and_styled_headings_only() -> None:
    page = '<h2>Install</h2><p class="p_Heading3">Linux &amp; macOS</p><p class="p_Normal">Install</p>'
    marked = wp.mark_headings("Intro\nInstall\nLinux & macOS\nRun the installer.", page)
    assert "## Install" in marked and "### Linux & macOS" in marked and "Intro" in marked
    assert wp.mark_headings("Plain text only", "<p>no headings</p>") == "Plain text only"
