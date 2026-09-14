"""Unit tests for community summary parsing."""

from __future__ import annotations

from app.graph.communities import _parse_summary_response


def test_parse_valid_response() -> None:
    title, summary = _parse_summary_response(
        '{"title": "Ingest cluster", "summary": "Slack and code ingestion feed the KB."}'
    )
    assert title == "Ingest cluster"
    assert summary == "Slack and code ingestion feed the KB."


def test_parse_strips_fences() -> None:
    text = '```json\n{"title": "T", "summary": "S"}\n```'
    title, summary = _parse_summary_response(text)
    assert (title, summary) == ("T", "S")


def test_parse_returns_empty_on_garbage() -> None:
    title, summary = _parse_summary_response("sorry, no idea")
    assert (title, summary) == ("", "")


def test_parse_returns_empty_on_missing_fields() -> None:
    title, summary = _parse_summary_response('{"foo": "bar"}')
    assert (title, summary) == ("", "")
