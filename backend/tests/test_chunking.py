"""Unit tests for structure-aware markdown chunking."""

from __future__ import annotations

from app.connectors.chunking import chunk_markdown, chunk_text

SIZE = 400


def _doc() -> str:
    table = "\n".join(["| Step | Command |", "|------|---------|"] + [f"| {i} | run-{i}.sh |" for i in range(40)])
    return (
        "# Deploy Guide\n\n" + "Intro. " * 30 + "\n\n"
        "## Install\n\n### Linux\n\n" + "Use the package. " * 20 + "\n\n"
        "```bash\n# a comment, not a heading\nmake install\n```\n\n"
        "### Windows\n\n" + table + "\n\n"
        "## Troubleshooting\n\nCheck the logs.\n"
    )


def test_small_documents_are_returned_unchanged() -> None:
    text = "# Title\n\nshort body"
    assert chunk_markdown(text, SIZE) == [text]


def test_text_without_structure_matches_plain_chunking() -> None:
    text = "Plain paragraph. " * 100
    assert chunk_markdown(text, SIZE, 50) == chunk_text(text, SIZE, 50)


def test_chunks_carry_their_heading_path() -> None:
    chunks = chunk_markdown(_doc(), SIZE)
    linux = next(c for c in chunks if "Use the package." in c)
    assert linux.startswith("Deploy Guide > Install > Linux\n\n")
    windows = [c for c in chunks if "run-" in c]
    assert windows and all(c.startswith("Deploy Guide > Install > Windows\n\n") for c in windows)


def test_headings_inside_code_fences_are_content() -> None:
    chunks = chunk_markdown(_doc(), SIZE)
    fence = next(c for c in chunks if "make install" in c)
    assert "```bash\n# a comment, not a heading\nmake install\n```" in fence
    assert not any(c.startswith("a comment") or "> a comment" in c for c in chunks)


def test_oversized_tables_split_by_row_with_header_repeated() -> None:
    table_chunks = [c for c in chunk_markdown(_doc(), SIZE) if "run-" in c]
    assert len(table_chunks) > 1
    for c in table_chunks:
        assert "| Step | Command |\n|------|---------|" in c
        assert len(c) <= SIZE
    rows = [line for c in table_chunks for line in c.splitlines() if line.startswith("| ") and "run-" in line]
    assert len(rows) == 40  # every row kept exactly once


def test_every_word_survives() -> None:
    doc = _doc()
    joined = "\n".join(chunk_markdown(doc, SIZE))
    for line in doc.splitlines():
        if line.strip() and not line.startswith("#"):
            assert line.strip() in joined
