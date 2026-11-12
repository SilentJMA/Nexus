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
            # A new section starts a new chunk when it is a table, or when the
            # chunk so far is already substantial: merged sections blur what a
            # chunk is about (a table glued onto the end of an unrelated
            # section is found by neither topic).
            new_section = current and path != current_path and (
                kind == "table" or len("\n\n".join(current)) >= size // 3
            )
            if new_section or (current and len("\n\n".join(current + [addition])) > size):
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


_LOCATION = re.compile(r"^[ \t]*\[\[(page|slide) (\d+)\]\][ \t]*$", re.MULTILINE)


def locate_chunks(chunks: list[str]) -> list[tuple[str, dict[str, int]]]:
    """Read the ``[[page N]]`` / ``[[slide N]]`` markers the document parser
    leaves, and return each chunk without them, with where it sits.

    A chunk spans from the page it starts on to the last page that begins
    inside it: ``{"page_start": 3, "page_end": 4}`` (or ``slide_start`` /
    ``slide_end``). Text with no markers comes back unchanged with ``{}``.
    A chunk left with nothing but a heading path once its markers are removed
    is dropped.
    """
    if not any(_LOCATION.search(chunk) for chunk in chunks):
        return [(chunk, {}) for chunk in chunks]
    located: list[tuple[str, dict[str, int]]] = []
    current: tuple[str, int] | None = None
    for chunk in chunks:
        marks = list(_LOCATION.finditer(chunk))
        start = current
        if marks:
            before = chunk[: marks[0].start()].strip()
            after = _LOCATION.sub("", chunk[marks[0].end():]).strip()
            # Only a heading path (or nothing) before the first marker: the
            # chunk's content starts on the marked page.
            if "\n" not in before:
                start = (marks[0].group(1), int(marks[0].group(2)))
            if "\n" not in before and not after:
                current = (marks[-1].group(1), int(marks[-1].group(2)))
                continue
            current = (marks[-1].group(1), int(marks[-1].group(2)))
        # The last page that has text of this chunk on it (a marker at the
        # very end opens a page the chunk does not reach).
        end = start
        for i, mark in enumerate(marks):
            following = chunk[mark.end(): marks[i + 1].start() if i + 1 < len(marks) else len(chunk)]
            if following.strip():
                end = (mark.group(1), int(mark.group(2)))
        text = re.sub(r"\n{3,}", "\n\n", _LOCATION.sub("", chunk)).strip("\n")
        where: dict[str, int] = {}
        if start is not None:
            kind = start[0]
            last = end[1] if end and end[0] == kind else start[1]
            where = {f"{kind}_start": start[1], f"{kind}_end": max(start[1], last)}
        located.append((text, where))
    return located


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
    located = locate_chunks(chunks)
    multi = len(located) > 1
    rows: list[EmbeddingRow] = []

    for i, (text, where) in enumerate(located):
        ref = f"{doc.source_ref}#chunk-{i}" if multi else doc.source_ref
        rows.append(EmbeddingRow(
            source_id=source_id,
            source_ref=ref,
            content=text,
            raw_summary=raw_summary if i == 0 else f"{doc.source_ref} (chunk {i + 1}/{len(located)})",
            metadata={
                **doc.metadata,
                **where,
                "chunk_index": i,
                "total_chunks": len(located),
            },
        ))
    return rows
