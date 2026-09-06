"""Document parsing with Surya OCR and Marker PDF conversion.

Lazy-loads models on first use (~650MB). Gated behind the
``ingestion.enable_ocr`` config flag — when disabled, falls back to
pdfplumber for PDFs and raises for image files.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class ParsedDocument:
    text: str
    tables: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


class DocumentParser:
    """Parse PDFs, images, and office docs into structured text."""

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
            return self._parse_office(file_path)
        return self._parse_text(file_path)

    def _parse_pdf(self, file_path: Path) -> ParsedDocument:
        if self._enable_ocr:
            return self._parse_pdf_marker(file_path)
        return self._parse_pdf_pdfplumber(file_path)

    def _parse_pdf_pdfplumber(self, file_path: Path) -> ParsedDocument:
        import pdfplumber

        pages: list[str] = []
        with pdfplumber.open(file_path) as pdf:
            for page in pdf.pages:
                text = page.extract_text()
                if text:
                    pages.append(text)
        return ParsedDocument(
            text="\n\n".join(pages),
            metadata={"pages": len(pages), "parser": "pdfplumber"},
        )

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
        from docx import Document

        doc = Document(str(file_path))
        paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
        return ParsedDocument(
            text="\n\n".join(paragraphs),
            metadata={"parser": "python-docx", "paragraphs": len(paragraphs)},
        )

    def _parse_pptx(self, file_path: Path) -> ParsedDocument:
        from pptx import Presentation

        prs = Presentation(str(file_path))
        slides_text: list[str] = []
        for i, slide in enumerate(prs.slides, 1):
            parts: list[str] = []
            for shape in slide.shapes:
                if shape.has_text_frame:
                    text = shape.text_frame.text.strip()
                    if text:
                        parts.append(text)
            if parts:
                slides_text.append(f"## Slide {i}\n\n" + "\n\n".join(parts))
        return ParsedDocument(
            text="\n\n".join(slides_text),
            metadata={"parser": "python-pptx", "slides": len(prs.slides)},
        )

    def _parse_xlsx(self, file_path: Path) -> ParsedDocument:
        from openpyxl import load_workbook

        wb = load_workbook(str(file_path), read_only=True, data_only=True)
        sheets_text: list[str] = []
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows = []
            for row in ws.iter_rows(values_only=True):
                cells = [str(c) if c is not None else "" for c in row]
                if any(cells):
                    rows.append(" | ".join(cells))
            if rows:
                sheets_text.append(f"## {sheet_name}\n\n" + "\n".join(rows))
        wb.close()
        return ParsedDocument(
            text="\n\n".join(sheets_text),
            metadata={"parser": "openpyxl", "sheets": len(wb.sheetnames)},
        )

    def _parse_text(self, file_path: Path) -> ParsedDocument:
        return ParsedDocument(
            text=file_path.read_text(encoding="utf-8", errors="replace"),
            metadata={"parser": "plaintext"},
        )
