"""Shared text chunking and EmbeddingRow assembly for all connectors."""

from __future__ import annotations

import re
from uuid import UUID

from app.connectors.base import EmbeddingRow, RawDocument

CHUNK_SIZE = 1500
CHUNK_OVERLAP = 200


def chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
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


_LANGUAGE_SPLITTERS: dict[str, list[re.Pattern[str]]] = {
    "python": [
        re.compile(r"^(?=class \w)", re.MULTILINE),
        re.compile(r"^(?=def \w)", re.MULTILINE),
    ],
    "javascript": [
        re.compile(r"^(?=(?:export )?(?:class|function) \w)", re.MULTILINE),
        re.compile(r"^(?=(?:const|let|var) \w+ = (?:async )?\()", re.MULTILINE),
    ],
    "typescript": [
        re.compile(r"^(?=(?:export )?(?:class|function|interface|type) \w)", re.MULTILINE),
        re.compile(r"^(?=(?:export )?(?:const|let) \w+ = (?:async )?\()", re.MULTILINE),
    ],
    "go": [
        re.compile(r"^(?=func )", re.MULTILINE),
        re.compile(r"^(?=type \w+ struct)", re.MULTILINE),
    ],
    "rust": [
        re.compile(r"^(?=(?:pub )?(?:fn|struct|enum|impl|trait) )", re.MULTILINE),
    ],
    "java": [
        re.compile(r"^(?=\s*(?:public|private|protected|static)?\s*class )", re.MULTILINE),
        re.compile(r"^(?=\s*(?:public|private|protected|static)?\s*\w+\s+\w+\s*\()", re.MULTILINE),
    ],
    "ruby": [
        re.compile(r"^(?=\s*(?:class|module|def) )", re.MULTILINE),
    ],
}


def chunk_code(text: str, language: str, size: int = CHUNK_SIZE) -> list[str]:
    """Split code using language-specific boundaries, falling back to line-based chunking."""
    patterns = _LANGUAGE_SPLITTERS.get(language, [])
    if not patterns:
        return chunk_text(text, size, CHUNK_OVERLAP)

    split_points = {0}
    for pattern in patterns:
        for match in pattern.finditer(text):
            split_points.add(match.start())
    split_points.add(len(text))

    sorted_points = sorted(split_points)

    segments: list[str] = []
    for i in range(len(sorted_points) - 1):
        segment = text[sorted_points[i] : sorted_points[i + 1]].rstrip()
        if segment:
            segments.append(segment)

    chunks: list[str] = []
    current = ""
    for segment in segments:
        if len(current) + len(segment) + 1 > size and current:
            chunks.append(current)
            current = segment
        else:
            current = current + "\n" + segment if current else segment

    if current:
        chunks.append(current)

    final: list[str] = []
    for c in chunks:
        if len(c) > size:
            final.extend(chunk_text(c, size, CHUNK_OVERLAP))
        else:
            final.append(c)

    return final


def is_code_language(language: str) -> bool:
    """Whether a language has a registered splitter for code-aware chunking."""
    return language in _LANGUAGE_SPLITTERS


def chunks_to_rows(
    doc: RawDocument,
    chunks: list[str],
    source_id: UUID,
    *,
    raw_summary: str = "",
) -> list[EmbeddingRow]:
    """Convert chunks into EmbeddingRow objects with chunk-indexed source_refs.

    The raw_summary is used for the first chunk; subsequent chunks get a
    positional summary like "url (chunk 2/5)".
    """
    multi = len(chunks) > 1
    rows: list[EmbeddingRow] = []

    for i, text in enumerate(chunks):
        ref = f"{doc.source_ref}#chunk-{i}" if multi else doc.source_ref
        rows.append(EmbeddingRow(
            source_id=source_id,
            source_ref=ref,
            content=text,
            raw_summary=raw_summary if i == 0 else f"{doc.source_ref} (chunk {i + 1}/{len(chunks)})",
            metadata={
                **doc.metadata,
                "chunk_index": i,
                "total_chunks": len(chunks),
            },
        ))
    return rows
