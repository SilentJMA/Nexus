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


_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^[ \t]*(```|~~~)")
_TABLE_ROW = re.compile(r"^[ \t]*\|")
_TABLE_RULE = re.compile(r"^[ \t]*\|?[ \t]*:?-{3,}:?[ \t]*(\|[ \t]*:?-{3,}:?[ \t]*)*\|?[ \t]*$")


def _markdown_blocks(text: str) -> list[tuple[list[str], str, str]]:
    """Split markdown into ``(heading_path, kind, block)``; kind is text, table, or code.

    Headings inside code fences are content, not structure.
    """
    blocks: list[tuple[list[str], str, str]] = []
    path: list[tuple[int, str]] = []
    buf: list[str] = []
    kind = "text"

    def flush() -> None:
        nonlocal buf, kind
        block = "\n".join(buf).strip("\n")
        if block.strip():
            blocks.append(([title for _, title in path], kind, block))
        buf, kind = [], "text"

    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if _FENCE.match(line):
            flush()
            marker = _FENCE.match(line).group(1)
            buf = [line]
            i += 1
            while i < len(lines):
                buf.append(lines[i])
                if lines[i].strip().startswith(marker):
                    break
                i += 1
            kind = "code"
            flush()
        elif (m := _HEADING.match(line)):
            flush()
            level = len(m.group(1))
            path = [(lvl, title) for lvl, title in path if lvl < level] + [(level, m.group(2))]
        elif _TABLE_ROW.match(line) and i + 1 < len(lines) and _TABLE_RULE.match(lines[i + 1]):
            flush()
            while i < len(lines) and _TABLE_ROW.match(lines[i]):
                buf.append(lines[i])
                i += 1
            kind = "table"
            flush()
            continue
        elif not line.strip():
            flush()
        else:
            buf.append(line)
        i += 1
    flush()
    return blocks


def _split_table(table: str, size: int) -> list[str]:
    """Split an oversized table by rows, repeating the header on every piece."""
    rows = table.split("\n")
    header, body = rows[:2], rows[2:]
    pieces: list[str] = []
    current = list(header)
    for row in body:
        if len("\n".join(current + [row])) > size and len(current) > len(header):
            pieces.append("\n".join(current))
            current = list(header)
        current.append(row)
    pieces.append("\n".join(current))
    return pieces


def chunk_markdown(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Chunk markdown along its structure.

    Each chunk opens with the heading path of its content (``Guide > Install >
    Linux``) so a passage retrieved on its own still says what it is about.
    Tables and code fences stay whole (an oversized table is split by rows with
    its header repeated); consecutive small sections share a chunk. Text with no
    headings or tables falls back to :func:`chunk_text`.
    """
    if len(text) <= size:
        return [text]
    blocks = _markdown_blocks(text)
    if not any(kind == "table" or path for path, kind, _ in blocks):
        return chunk_text(text, size, overlap)

    chunks: list[str] = []
    current: list[str] = []
    current_path: list[str] | None = None

    def emit() -> None:
        nonlocal current, current_path
        if current:
            chunks.append("\n\n".join(current))
        current, current_path = [], None

    for path, kind, block in blocks:
        crumb = " > ".join(path)
        body_budget = size - (len(crumb) + 2 if crumb else 0)
        if len(block) <= body_budget:
            pieces = [block]
        elif kind == "table":
            pieces = _split_table(block, body_budget)
        else:
            pieces = chunk_text(block, max(body_budget, size // 2), overlap)
        for piece in pieces:
            addition = piece if path == current_path else (f"{crumb}\n\n{piece}" if crumb else piece)
            if current and len("\n\n".join(current + [addition])) > size:
                emit()
                addition = f"{crumb}\n\n{piece}" if crumb else piece
            current.append(addition)
            current_path = path
    emit()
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
