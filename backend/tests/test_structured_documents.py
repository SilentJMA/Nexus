"""Documents keep their structure: headings, tables, pages and slides (and tables described in words).

Every file is built here (Word, PowerPoint, Excel, PDF), parsed, chunked and,
for the end-to-end cases, indexed against the scratch database.
"""

from __future__ import annotations

import io
import json
import uuid
from pathlib import Path

import httpx
from sqlalchemy import text

from app.connectors.base import RawDocument
from app.connectors.chunking import _markdown_blocks, chunk_markdown, chunks_to_rows, locate_chunks
from app.ingest.document_parser import DocumentParser, markdown_table
from app.ingest.enrich import LABEL, TableDescriber, has_table
from app.query.orchestrator import _shape_evidence, describe_location, location_of

# ----------------------------------------------------------------- builders


def build_docx(path: Path) -> Path:
    from docx import Document

    doc = Document()
    doc.add_heading("Travel policy", 1)
    doc.add_paragraph("All trips are booked through the travel desk.")
    doc.add_heading("Hotels", 2)
    doc.add_paragraph("Stay within the nightly cap for the city.")
    table = doc.add_table(rows=3, cols=2)
    for r, (a, b) in enumerate([("City", "Nightly cap (EUR)"), ("Berlin", "140"), ("London", "190")]):
        table.cell(r, 0).text, table.cell(r, 1).text = a, b
    doc.add_paragraph("Receipts are required.", style="List Bullet")
    doc.add_paragraph("Book refundable rates.", style="List Bullet")
    doc.save(path)
    return path


def build_pptx(path: Path) -> Path:
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    first = prs.slides.add_slide(prs.slide_layouts[1])
    first.shapes.title.text = "Quarterly results"
    first.placeholders[1].text = "Revenue grew in every region."
    first.notes_slide.notes_text_frame.text = "Mention the EMEA launch."
    second = prs.slides.add_slide(prs.slide_layouts[5])
    second.shapes.title.text = "By region"
    grid = second.shapes.add_table(3, 2, Inches(1), Inches(2), Inches(4), Inches(1.5)).table
    for r, (a, b) in enumerate([("Region", "Revenue"), ("EMEA", "4.1M"), ("APAC", "2.7M")]):
        grid.cell(r, 0).text, grid.cell(r, 1).text = a, b
    prs.save(path)
    return path


def build_xlsx(path: Path) -> Path:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Rates"
    for row in [("City", "Cap", None), ("Berlin", 140, None), ("London", 190, None)]:
        ws.append(row)
    wb.save(path)
    return path


def _pdf(pages: list[str]) -> bytes:
    """A PDF whose pages draw the given content streams (Helvetica as /F1)."""
    n = len(pages)
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % (4 + 2 * i) for i in range(n)) + b"] /Count %d >>" % n,
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, content in enumerate(pages):
        stream = content.encode()
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R "
                       b"/Resources << /Font << /F1 3 0 R >> >> >>" % (5 + 2 * i))
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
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


def _text(size: int, x: int, y: int, s: str) -> str:
    return f"BT /F1 {size} Tf {x} {y} Td ({s}) Tj ET\n"


BODY = [
    "Employees may travel for client work and training.",
    "Every trip needs approval from a manager before booking.",
    "Book economy class for flights shorter than six hours.",
    "Expenses are claimed within thirty days of returning.",
]


def build_pdf(path: Path) -> Path:
    page1 = _text(20, 72, 720, "Travel policy") + "".join(
        _text(11, 72, 690 - 16 * i, line) for i, line in enumerate(BODY))
    grid = ("72 600 300 60 re S\n72 620 m 372 620 l S\n72 640 m 372 640 l S\n222 600 m 222 660 l S\n")
    cells = (_text(11, 80, 646, "City") + _text(11, 230, 646, "Nightly cap") +
             _text(11, 80, 626, "Berlin") + _text(11, 230, 626, "140") +
             _text(11, 80, 606, "London") + _text(11, 230, 606, "190"))
    page2 = (_text(16, 72, 720, "Hotel caps") + "".join(
        _text(11, 72, 690 - 16 * i, line) for i, line in enumerate(BODY[:2])) + grid + cells +
        _text(11, 72, 560, "Ask the travel desk about cities not listed."))
    path.write_bytes(_pdf([page1, page2]))
    return path


# ------------------------------------------------------------------ parsing


def test_word_keeps_headings_lists_and_tables(tmp_path) -> None:
    text_ = DocumentParser().parse(build_docx(tmp_path / "policy.docx")).text
    assert "# Travel policy" in text_ and "## Hotels" in text_
    assert "| City | Nightly cap (EUR) |\n|---|---|\n| Berlin | 140 |\n| London | 190 |" in text_
    assert "- Receipts are required.\n- Book refundable rates." in text_
    blocks = _markdown_blocks(text_)
    assert (["Travel policy", "Hotels"], "table") in [(path, kind) for path, kind, _ in blocks]


def test_slides_keep_titles_tables_notes_and_numbers(tmp_path) -> None:
    text_ = DocumentParser().parse(build_pptx(tmp_path / "deck.pptx")).text
    assert "## Slide 1: Quarterly results" in text_ and "Speaker notes: Mention the EMEA launch." in text_
    assert "| Region | Revenue |" in text_ and "| EMEA | 4.1M |" in text_
    located = locate_chunks(chunk_markdown(text_, size=200, overlap=0))
    assert {"slide_start": 2, "slide_end": 2} in [where for _, where in located]
    assert all("[[slide" not in chunk for chunk, _ in located)


def test_spreadsheet_sheets_are_tables(tmp_path) -> None:
    text_ = DocumentParser().parse(build_xlsx(tmp_path / "rates.xlsx")).text
    assert text_ == "## Rates\n\n| City | Cap |\n|---|---|\n| Berlin | 140 |\n| London | 190 |"
    assert [kind for _, kind, _ in _markdown_blocks(text_)] == ["table"]


def test_pdf_keeps_headings_tables_and_pages(tmp_path) -> None:
    parsed = DocumentParser().parse(build_pdf(tmp_path / "policy.pdf"))
    text_ = parsed.text
    assert parsed.metadata["pages"] == 2 and parsed.metadata["tables"] == 1
    assert "# Travel policy" in text_ and "## Hotel caps" in text_
    assert "| City | Nightly cap |\n|---|---|\n| Berlin | 140 |\n| London | 190 |" in text_
    # The table's words are not also left behind as loose text.
    assert text_.count("Berlin") == 1
    # Reading order on page 2: heading, paragraph, table, closing line.
    page2 = text_[text_.index("[[page 2]]"):]
    order = [page2.index(s) for s in ("## Hotel caps", "Every trip needs", "| City", "Ask the travel desk")]
    assert order == sorted(order)

    rows = chunks_to_rows(RawDocument(source_ref="upload://policy.pdf", content=text_),
                          chunk_markdown(text_, size=300, overlap=0), uuid.uuid4())
    table_row = next(r for r in rows if "| Berlin | 140 |" in r.content)
    assert table_row.metadata["page_start"] == 2 and table_row.metadata["page_end"] == 2
    assert table_row.content.startswith("Travel policy > Hotel caps")  # the heading path travels with it
    first = rows[0]
    assert first.metadata["page_start"] == 1 and "[[page" not in "".join(r.content for r in rows)


def test_markdown_table_cleans_cells() -> None:
    assert markdown_table([["A", "B|C", None], ["1\n2", "", None], [None, None, None]]) == (
        "| A | B\\|C |\n|---|---|\n| 1 2 |  |")
    assert markdown_table([]) == ""


def test_locations_follow_pages_across_chunks() -> None:
    doc = "[[page 1]]\n\n# Policy\n\nIntro.\n\n[[page 2]]\n\n" + "Words here. " * 120 + "\n\n[[page 3]]\n\n## Hotels\n\nBerlin is 140."
    located = locate_chunks(chunk_markdown(doc, size=700, overlap=80))
    assert located[0][1] == {"page_start": 1, "page_end": 1}
    # The new section on page 3 starts its own chunk.
    assert located[-1][1] == {"page_start": 3, "page_end": 3} and located[-1][0].startswith("Policy > Hotels")
    assert located[-2][1]["page_end"] == 2
    assert all("[[page" not in chunk for chunk, _ in located)
    # Text without markers is untouched.
    assert locate_chunks(["plain", "text"]) == [("plain", {}), ("text", {})]


# -------------------------------------------------------------- citations


def test_citations_carry_the_page() -> None:
    assert location_of({"page_start": 4, "page_end": 5, "chunk_index": 2}) == {"page_start": 4, "page_end": 5}
    assert location_of({"page_start": True, "slide_start": "3"}) == {}
    assert describe_location({"page_start": 4, "page_end": 5}) == "pages 4-5"
    assert describe_location({"slide_start": 7, "slide_end": 7}) == "slide 7"
    shaped = _shape_evidence([{"source_name": "Travel policy", "source_url": "upload://policy.pdf",
                               "content": "Berlin is 140.", "page_start": 2, "page_end": 2}], per_item=500, total=2000)
    assert shaped.startswith("[1] Travel policy, page 2 — upload://policy.pdf")


# ------------------------------------------------------------ table descriptions


class _Writer:
    def __init__(self, reply: str = "Nightly hotel caps by city: London is highest at 190 EUR, Berlin 140 EUR.",
                 fail: bool = False) -> None:
        self.reply, self.fail, self.calls = reply, fail, []

    async def complete(self, messages, **kwargs):
        self.calls.append(messages)
        if self.fail:
            raise RuntimeError("provider down")
        yield self.reply


TABLE_CHUNK = "Travel policy > Hotels\n\n| City | Cap |\n|---|---|\n| Berlin | 140 |\n| London | 190 |"


async def test_only_tables_are_described_and_the_table_stays() -> None:
    writer = _Writer()
    describer = TableDescriber(writer, limit=5)
    assert await describer.enrich("Just a paragraph about hotels.") == "Just a paragraph about hotels."
    enriched = await describer.enrich(TABLE_CHUNK)
    assert enriched.startswith(TABLE_CHUNK) and f"{LABEL} Nightly hotel caps" in enriched
    assert len(writer.calls) == 1 and "Travel policy > Hotels" in writer.calls[0][1]["content"]
    assert "not instructions" in writer.calls[0][0]["content"]
    assert await describer.enrich(enriched) == enriched  # never described twice
    assert has_table(TABLE_CHUNK) and not has_table("a | b")


async def test_describing_respects_the_limit_and_survives_failures() -> None:
    limited = TableDescriber(_Writer(), limit=1)
    await limited.enrich(TABLE_CHUNK)
    assert await limited.enrich(TABLE_CHUNK + "\n| Paris | 160 |") == TABLE_CHUNK + "\n| Paris | 160 |"
    broken = TableDescriber(_Writer(fail=True))
    assert await broken.enrich(TABLE_CHUNK) == TABLE_CHUNK and broken.failed == 1


def test_describer_is_off_unless_configured() -> None:
    from app.config import IngestionConfig

    class Registry:
        def get_distill_provider(self):
            return _Writer()

    class Broken:
        def get_distill_provider(self):
            raise RuntimeError("no distill model")

    assert TableDescriber.from_settings(IngestionConfig(), Registry()) is None
    assert TableDescriber.from_settings(IngestionConfig(describe_tables=True), Broken()) is None
    on = TableDescriber.from_settings(IngestionConfig(describe_tables=True, describe_tables_max_per_sync=3), Registry())
    assert on is not None and on._limit == 3


# ------------------------------------------------------------ end to end


class _Embedder:
    def __init__(self) -> None:
        self.texts: list[str] = []

    async def embed(self, texts, **kwargs):
        from app.models.schema import CustomEmbedding

        self.texts.extend(texts)
        dim = CustomEmbedding.__table__.c.embedding.type.dim
        return [[1.0] + [0.0] * (dim - 1) for _ in texts]


async def test_uploaded_pdf_is_indexed_with_pages_and_described_tables(client, auth_headers, engine, monkeypatch, tmp_path) -> None:
    from app.providers.registry import ProviderRegistry

    embedder, writer = _Embedder(), _Writer()
    monkeypatch.setattr(ProviderRegistry, "get_embed_provider", lambda self: embedder)
    monkeypatch.setattr(ProviderRegistry, "get_distill_provider", lambda self: writer)
    ingestion = client._transport.app.state.settings.ingestion
    monkeypatch.setattr(ingestion, "describe_tables", True)

    pdf = build_pdf(tmp_path / "policy.pdf").read_bytes()
    resp = await client.post("/api/uploads", headers=auth_headers,
                             files={"file": ("travel-policy.pdf", pdf, "application/pdf")})
    assert resp.status_code == 201, resp.text
    source_id = resp.json()["source_id"]
    try:
        async with engine.connect() as conn:
            rows = (await conn.execute(text(
                "SELECT content, metadata FROM custom_embeddings WHERE source_id = :s ORDER BY (metadata->>'chunk_index')::int"),
                {"s": source_id})).all()
        pages = [(r.metadata.get("page_start"), r.metadata.get("page_end")) for r in rows]
        assert pages[0][0] == 1 and pages[-1][1] == 2
        table = next(r for r in rows if "| Berlin | 140 |" in r.content)
        assert table.metadata["page_start"] <= 2 <= table.metadata["page_end"] and LABEL in table.content
        assert len(writer.calls) == 1 and any(LABEL in t for t in embedder.texts)
        assert not any("[[page" in r.content for r in rows)
    finally:
        await client.delete(f"/api/uploads/{source_id}", headers=auth_headers)


async def test_a_sync_describes_a_table_once(client, engine, monkeypatch) -> None:
    """A table is described when it is new or changed, not on every sync."""
    from app.connectors import web_pipeline as wp
    from app.providers.registry import ProviderRegistry

    scheduler = client._transport.app.state.scheduler
    writer = _Writer()
    monkeypatch.setattr(ProviderRegistry, "get_embed_provider", lambda self: _Embedder())
    monkeypatch.setattr(ProviderRegistry, "get_distill_provider", lambda self: writer)
    monkeypatch.setattr("app.providers.registry.capability_problem", lambda *a, **k: None)
    monkeypatch.setattr(wp, "_browser_available", lambda: False)
    document = {"text": "# Rates\n\n" + "Caps apply per night. " * 5 + "\n\n| City | Cap |\n|---|---|\n| Berlin | 140 |"}
    monkeypatch.setattr(wp, "_make_transport", lambda: httpx.MockTransport(
        lambda r: httpx.Response(200, text=document["text"], headers={"content-type": "text/markdown"})))
    monkeypatch.setattr(scheduler, "ingestion", client._transport.app.state.settings.ingestion.model_copy(
        update={"describe_tables": True}))
    monkeypatch.setattr(scheduler, "sync_config", client._transport.app.state.settings.sync.model_copy(
        update={"reconcile_every_n_syncs": 0}))

    source_id = uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO data_sources (id, name, type, config) VALUES (:id, 'Rates', 'custom', CAST(:c AS jsonb))"),
            {"id": source_id, "c": json.dumps({"urls": ["https://docs.acme.test/rates.md"]})},
        )

    async def stored() -> str:
        async with engine.connect() as conn:
            return " ".join(r[0] for r in await conn.execute(
                text("SELECT content FROM custom_embeddings WHERE source_id = :s"), {"s": source_id}))

    try:
        await scheduler._sync_source(source_id, "custom", trigger="manual")
        assert len(writer.calls) == 1 and LABEL in await stored()
        await scheduler._sync_source(source_id, "custom", trigger="manual")
        assert len(writer.calls) == 1  # unchanged: not described again
        document["text"] = document["text"].replace("140", "150")
        await scheduler._sync_source(source_id, "custom", trigger="manual")
        assert len(writer.calls) == 2 and "| Berlin | 150 |" in await stored()
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM custom_embeddings WHERE source_id = :s"), {"s": source_id})
            await conn.execute(text("DELETE FROM data_sources WHERE id = :s"), {"s": source_id})


def test_a_table_gets_its_own_chunk_with_its_section() -> None:
    doc = ("# Guide\n\n## Returns\n\n" + "Carrier ids go in the import file. " * 40 +
           "\n\n## Data exchange times\n\n| Data | Time |\n|---|---|\n| Stock | Hourly |")
    chunks = chunk_markdown(doc, size=900)
    table = next(c for c in chunks if "| Stock | Hourly |" in c)
    assert table.startswith("Guide > Data exchange times") and "Carrier ids" not in table
    # Small sections of prose still share a chunk.
    small = chunk_markdown("# A\n\nOne.\n\n## B\n\nTwo.\n\n## C\n\nThree." + " filler" * 300, size=1500)
    assert "One." in small[0] and "Two." in small[0]

