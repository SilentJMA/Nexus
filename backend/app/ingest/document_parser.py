"""Turn PDFs, Office files and text into structured Markdown.

The output keeps what retrieval needs and plain text extraction loses:

- **Headings** become ``#`` lines (Word heading styles; PDF lines set clearly
  larger than the body text; a slide's title), so the chunker can prefix every
  chunk with where it sits in the document (``Travel policy > Hotels``).
- **Tables** become Markdown tables, kept whole by the chunker (a long one is
  split by rows with its header repeated). Word tables were previously dropped
  and PDF tables flattened into runs of words.
- **Where things are**: a ``[[page N]]`` or ``[[slide N]]`` line marks where a
  page or slide starts. The chunker turns these into chunk metadata (so an
  answer can cite "page 12") and removes them from the text.

Scanned PDFs and images need OCR (``ingestion.enable_ocr``; Surya and Marker,
optional, with licence terms to review).
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

logger = logging.getLogger(__name__)

MAX_SHEET_ROWS = 5_000           # rows read per spreadsheet sheet
_HEADING_RATIO = 1.2             # a PDF line this much larger than the body is a heading
_MAX_HEADING_CHARS = 120


@dataclass
class ParsedDocument:
    text: str
    tables: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


def location_marker(kind: str, number: int) -> str:
    """The line that says "page/slide ``number`` starts here" (see app.connectors.chunking)."""
    return f"[[{kind} {number}]]"


def _cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return re.sub(r"\s+", " ", text).strip().replace("|", "\\|")


def markdown_table(rows: Iterable[Iterable[Any]]) -> str:
    """Rows as a Markdown table; the first row is the header. Empty columns at the right are dropped."""
    cleaned = [[_cell(c) for c in row] for row in rows]
    cleaned = [row for row in cleaned if any(row)]
    if not cleaned:
        return ""
    width = max(len(row) for row in cleaned)
    while width > 1 and not any(len(row) >= width and row[width - 1] for row in cleaned):
        width -= 1
    cleaned = [(row + [""] * width)[:width] for row in cleaned]
    header, body = cleaned[0], cleaned[1:]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(row) + " |" for row in body]
    return "\n".join(lines)


# Office files are zip archives: a tiny file can expand to gigabytes of XML.
# These limits are far above any real document.
MAX_OFFICE_UNCOMPRESSED_BYTES = 500 * 1024 * 1024
MAX_OFFICE_ENTRIES = 10_000
MAX_OFFICE_RATIO = 200


class UnsafeArchiveError(ValueError):
    """An Office file whose contents would expand far beyond a real document."""


def check_office_archive(file_path: Path) -> None:
    """Refuse zip bombs before any parser decompresses them."""
    import zipfile

    try:
        with zipfile.ZipFile(file_path) as zf:
            infos = zf.infolist()
    except zipfile.BadZipFile as exc:
        raise UnsafeArchiveError("The file is not a valid Office document.") from exc
    if len(infos) > MAX_OFFICE_ENTRIES:
        raise UnsafeArchiveError("The document contains too many parts to process.")
    total = sum(i.file_size for i in infos)
    compressed = max(1, sum(i.compress_size for i in infos))
    if total > MAX_OFFICE_UNCOMPRESSED_BYTES or total / compressed > MAX_OFFICE_RATIO:
        raise UnsafeArchiveError("The document expands to more data than can be processed safely.")


class DocumentParser:
    """Parse PDFs, images, and office docs into structured Markdown."""

    def __init__(self, *, enable_ocr: bool = False) -> None:
        self._enable_ocr = enable_ocr
        self._pdf_converter: Any | None = None
        self._det_predictor: Any | None = None
        self._rec_predictor: Any | None = None

    def _ensure_models(self) -> None:
        if self._pdf_converter is not None:
            return
        if not self._enable_ocr:
            raise RuntimeError(
                "OCR models not loaded — set ingestion.enable_ocr: true in config"
            )
        from marker.converters.pdf import PdfConverter
        from surya.detection import DetectionPredictor
        from surya.recognition import RecognitionPredictor

        logger.info("Loading Surya/Marker models (first call — may download ~650MB)")
        self._det_predictor = DetectionPredictor()
        self._rec_predictor = RecognitionPredictor()
        self._pdf_converter = PdfConverter()
        logger.info("Models loaded")

    def parse(self, file_path: Path) -> ParsedDocument:
        ext = file_path.suffix.lower()
        if ext == ".pdf":
            return self._parse_pdf(file_path)
        if ext in {".jpg", ".jpeg", ".png", ".tiff", ".bmp", ".webp"}:
            return self._parse_image(file_path)
        if ext in {".docx", ".pptx", ".xlsx"}:
            check_office_archive(file_path)
            return self._parse_office(file_path)
        return self._parse_text(file_path)

    # ------------------------------------------------------------------ PDF

    def _parse_pdf(self, file_path: Path) -> ParsedDocument:
        if self._enable_ocr:
            return self._parse_pdf_marker(file_path)
        return self._parse_pdf_pdfplumber(file_path)

    def _parse_pdf_pdfplumber(self, file_path: Path) -> ParsedDocument:
        import pdfplumber

        parts: list[str] = []
        tables_found = 0
        with pdfplumber.open(file_path) as pdf:
            pages = []
            for page in pdf.pages:
                tables = [t for t in page.find_tables() if self._real_table(t)]
                boxes = [t.bbox for t in tables]
                outside = page.filter(lambda obj, boxes=boxes: not _inside_any(obj, boxes)) if boxes else page
                lines = outside.extract_text_lines(return_chars=True) or []
                pages.append((page, tables, lines))
            heading_levels = _heading_levels(line for _, _, lines in pages for line in lines)

            for number, (page, tables, lines) in enumerate(pages, 1):
                items: list[tuple[float, str]] = []
                for table in tables:
                    rendered = markdown_table(table.extract())
                    if rendered:
                        items.append((table.bbox[1], "\n" + rendered + "\n"))
                        tables_found += 1
                previous_bottom: float | None = None
                for line in lines:
                    text = line["text"].strip()
                    if not text:
                        continue
                    size = _line_size(line)
                    level = heading_levels.get(round(size, 1)) if len(text) <= _MAX_HEADING_CHARS else None
                    if level:
                        items.append((line["top"], "\n" + "#" * level + " " + text + "\n"))
                    else:
                        gap = line["top"] - previous_bottom if previous_bottom is not None else 0
                        # A gap wider than a line starts a new paragraph.
                        items.append((line["top"], ("\n" if gap > size * 1.2 else "") + text))
                    previous_bottom = line["bottom"]
                items.sort(key=lambda item: item[0])
                body = "\n".join(text for _, text in items).strip()
                if body:
                    parts.append(location_marker("page", number) + "\n\n" + body)
        text = re.sub(r"\n{3,}", "\n\n", "\n\n".join(parts))
        return ParsedDocument(
            text=text,
            metadata={"pages": len(pages), "tables": tables_found, "parser": "pdfplumber"},
        )

    @staticmethod
    def _real_table(table: Any) -> bool:
        """Ruled boxes that are really a table: at least 2 rows and 2 columns with text."""
        try:
            rows = table.extract()
        except Exception:
            return False
        filled = [row for row in rows if sum(1 for cell in row if cell and str(cell).strip()) >= 2]
        return len(filled) >= 2

    def _parse_pdf_marker(self, file_path: Path) -> ParsedDocument:
        self._ensure_models()
        result = self._pdf_converter(str(file_path))
        return ParsedDocument(
            text=result.markdown,
            metadata={
                "pages": len(result.pages) if hasattr(result, "pages") else 0,
                "parser": "marker",
            },
        )

    def _parse_image(self, file_path: Path) -> ParsedDocument:
        self._ensure_models()
        from PIL import Image as PILImage
        from surya.recognition import run_recognition

        image = PILImage.open(file_path).convert("RGB")
        results = run_recognition([image], self._rec_predictor)
        lines = [line.text for line in results[0].text_lines] if results else []
        return ParsedDocument(
            text="\n".join(lines),
            metadata={"parser": "surya", "line_count": len(lines)},
        )

    # --------------------------------------------------------------- Office

    def _parse_office(self, file_path: Path) -> ParsedDocument:
        ext = file_path.suffix.lower()
        if ext == ".docx":
            return self._parse_docx(file_path)
        if ext == ".pptx":
            return self._parse_pptx(file_path)
        if ext == ".xlsx":
            return self._parse_xlsx(file_path)
        return self._parse_text(file_path)

    def _parse_docx(self, file_path: Path) -> ParsedDocument:
        """Paragraphs, headings, lists and tables, in document order."""
        from docx import Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        doc = Document(str(file_path))
        blocks: list[str] = []
        tables = paragraphs = 0
        for element in doc.element.body.iterchildren():
            tag = element.tag.rsplit("}", 1)[-1]
            if tag == "tbl":
                table = Table(element, doc)
                rendered = markdown_table(_unique_cells(row.cells) for row in table.rows)
                if rendered:
                    blocks.append(rendered)
                    tables += 1
            elif tag == "p":
                paragraph = Paragraph(element, doc)
                text = paragraph.text.strip()
                if not text:
                    continue
                paragraphs += 1
                style = (paragraph.style.name if paragraph.style is not None else "") or ""
                level = _heading_level(style)
                if level:
                    blocks.append("#" * level + " " + text)
                elif style.lower().startswith("list"):
                    blocks.append("- " + text)
                else:
                    blocks.append(text)
        return ParsedDocument(
            text=_join_blocks(blocks),
            metadata={"parser": "python-docx", "paragraphs": paragraphs, "tables": tables},
        )

    def _parse_pptx(self, file_path: Path) -> ParsedDocument:
        """Each slide under its title, with its tables and speaker notes."""
        from pptx import Presentation

        prs = Presentation(str(file_path))
        slides_text: list[str] = []
        for i, slide in enumerate(prs.slides, 1):
            title_shape = slide.shapes.title
            title = title_shape.text_frame.text.strip() if title_shape is not None and title_shape.has_text_frame else ""
            parts: list[str] = [location_marker("slide", i), f"## Slide {i}" + (f": {title}" if title else "")]
            for shape in slide.shapes:
                if shape is title_shape:
                    continue
                if getattr(shape, "has_table", False) and shape.has_table:
                    rendered = markdown_table(
                        [cell.text for cell in row.cells] for row in shape.table.rows
                    )
                    if rendered:
                        parts.append(rendered)
                elif shape.has_text_frame:
                    text = shape.text_frame.text.strip()
                    if text:
                        parts.append(text)
            if slide.has_notes_slide:
                notes = slide.notes_slide.notes_text_frame.text.strip() if slide.notes_slide.notes_text_frame else ""
                if notes:
                    parts.append(f"Speaker notes: {notes}")
            slides_text.append("\n\n".join(parts))
        return ParsedDocument(
            text="\n\n".join(slides_text),
            metadata={"parser": "python-pptx", "slides": len(prs.slides)},
        )

    def _parse_xlsx(self, file_path: Path) -> ParsedDocument:
        """Each sheet as a Markdown table under the sheet's name."""
        from openpyxl import load_workbook

        wb = load_workbook(str(file_path), read_only=True, data_only=True)
        sheets_text: list[str] = []
        truncated = False
        try:
            for sheet_name in wb.sheetnames:
                rows = []
                for count, row in enumerate(wb[sheet_name].iter_rows(values_only=True)):
                    if count >= MAX_SHEET_ROWS:
                        truncated = True
                        break
                    rows.append(row)
                rendered = markdown_table(rows)
                if rendered:
                    sheets_text.append(f"## {sheet_name}\n\n{rendered}")
            names = list(wb.sheetnames)
        finally:
            wb.close()
        return ParsedDocument(
            text="\n\n".join(sheets_text),
            metadata={"parser": "openpyxl", "sheets": len(names), "truncated": truncated},
        )

    def _parse_text(self, file_path: Path) -> ParsedDocument:
        return ParsedDocument(
            text=file_path.read_text(encoding="utf-8", errors="replace"),
            metadata={"parser": "plaintext"},
        )


# ------------------------------------------------------------------ helpers

def _heading_level(style_name: str) -> int:
    name = style_name.strip().lower()
    if name == "title":
        return 1
    match = re.match(r"heading\s*(\d)", name)
    return min(int(match.group(1)), 6) if match else 0


def _unique_cells(cells: Iterable[Any]) -> list[str]:
    """A Word row's cells; a merged cell is reported once per column it spans, keep it once."""
    out: list[str] = []
    previous = None
    for cell in cells:
        if cell._tc is previous:
            continue
        previous = cell._tc
        out.append(cell.text)
    return out


def _join_blocks(blocks: list[str]) -> str:
    """Join blocks with blank lines, but keep consecutive list items together."""
    out: list[str] = []
    for block in blocks:
        if out and block.startswith("- ") and out[-1].split("\n")[-1].startswith("- "):
            out[-1] += "\n" + block
        else:
            out.append(block)
    return "\n\n".join(out)


def _inside_any(obj: dict[str, Any], boxes: list[tuple[float, float, float, float]]) -> bool:
    x = (obj.get("x0", 0) + obj.get("x1", 0)) / 2
    y = (obj.get("top", 0) + obj.get("bottom", 0)) / 2
    return any(x0 <= x <= x1 and top <= y <= bottom for x0, top, x1, bottom in boxes)


def _line_size(line: dict[str, Any]) -> float:
    """The size most of a line's characters are set in (a heading that shares
    a line with body text is not a heading line)."""
    sizes = Counter(round(c.get("size", 0), 1) for c in line.get("chars", []) if str(c.get("text", "")).strip())
    return sizes.most_common(1)[0][0] if sizes else 0.0


def _heading_levels(lines: Iterable[dict[str, Any]]) -> dict[float, int]:
    """Font sizes that mark headings, mapped to a level (largest = 1, at most 3).

    The body size is the size most characters are set in; a size at least
    ``_HEADING_RATIO`` times larger counts as a heading when it is used for
    short lines only.
    """
    weights: Counter[float] = Counter()
    longest: dict[float, int] = {}
    for line in lines:
        size = round(_line_size(line), 1)
        if not size:
            continue
        text = line.get("text", "").strip()
        weights[size] += len(text)
        longest[size] = max(longest.get(size, 0), len(text))
    if not weights:
        return {}
    body = weights.most_common(1)[0][0]
    candidates = sorted(
        (size for size in weights if size >= body * _HEADING_RATIO and longest[size] <= _MAX_HEADING_CHARS),
        reverse=True,
    )
    return {size: min(level, 3) for level, size in enumerate(candidates, 1)}
