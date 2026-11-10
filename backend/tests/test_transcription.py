"""Audio / video ingestion — chunking, response parsing, provider selection."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.config import TranscriptionConfig
from app.ingest import transcription as tr
from app.ingest.transcription import Segment, Transcript


def test_media_kind_by_extension() -> None:
    assert tr.media_kind("standup.MP3") == "audio"
    assert tr.media_kind(Path("demo/all-hands.mp4")) == "video"
    assert tr.media_kind("notes.pdf") is None


@pytest.mark.parametrize("seconds,expected", [(0, "0:00"), (75.9, "1:15"), (3725, "1:02:05")])
def test_format_timestamp(seconds, expected) -> None:
    assert tr.format_timestamp(seconds) == expected


def _transcript() -> Transcript:
    return Transcript([
        Segment(0.0, 4.0, "Welcome to the platform review."),
        Segment(4.0, 9.5, "Deploys now run from the release branch."),
        Segment(9.5, 9.6, "   "),
        Segment(70.0, 76.0, "The rollback command is make rollback."),
    ], language="en", duration=76.0)


def test_chunks_break_between_segments_and_keep_time_spans() -> None:
    chunks = tr.transcript_chunks(_transcript(), target_chars=60)
    assert [(c.start, c.end) for c in chunks] == [(0.0, 4.0), (4.0, 9.5), (70.0, 76.0)]
    assert chunks[0].text == "[0:00] Welcome to the platform review."
    assert chunks[2].text.startswith("[1:10] ")


def test_chunks_group_short_segments_together() -> None:
    chunks = tr.transcript_chunks(_transcript(), target_chars=1000)
    assert len(chunks) == 1 and (chunks[0].start, chunks[0].end) == (0.0, 76.0)
    assert "release branch. The rollback" in chunks[0].text


def test_empty_transcript_gives_no_chunks() -> None:
    assert tr.transcript_chunks(Transcript([Segment(0, 1, "  ")])) == []


def test_parse_api_response_with_segments() -> None:
    t = tr.parse_api_response({
        "language": "english", "duration": 12.5,
        "segments": [{"start": 0, "end": 5, "text": " Hello. "}, {"start": 5, "end": 12.5, "text": ""}],
    })
    assert (t.language, t.duration, len(t.segments)) == ("english", 12.5, 1)
    assert t.segments[0].text == "Hello."


def test_parse_api_response_text_only_becomes_one_segment() -> None:
    t = tr.parse_api_response({"text": "Just the words.", "duration": 30})
    assert [(s.start, s.end, s.text) for s in t.segments] == [(0.0, 30.0, "Just the words.")]


def test_factory_reports_how_to_fix_misconfiguration(monkeypatch) -> None:
    with pytest.raises(tr.TranscriptionUnavailable, match="switched off"):
        tr.get_transcriber(TranscriptionConfig(enabled=False))
    with pytest.raises(tr.TranscriptionUnavailable, match="local"):
        tr.get_transcriber(TranscriptionConfig(provider="banana"))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(tr.TranscriptionUnavailable, match="OPENAI_API_KEY"):
        tr.get_transcriber(TranscriptionConfig(provider="openai", model="whisper-1"))


def test_factory_selects_and_caches_adapters() -> None:
    local = tr.get_transcriber(TranscriptionConfig(provider="local", model="tiny"))
    assert local.name == "local" and local is tr.get_transcriber(TranscriptionConfig(provider="local", model="tiny"))
    hosted = tr.get_transcriber(TranscriptionConfig(provider="openai", model="whisper-1", api_key="k"))
    assert hosted.name == "openai"


def test_large_file_without_ffmpeg_explains_the_fix(tmp_path, monkeypatch) -> None:
    big = tmp_path / "all-hands.mp4"
    with open(big, "wb") as fh:
        fh.truncate(30 * 1024 * 1024)  # sparse 30 MB
    monkeypatch.setattr(tr.shutil, "which", lambda _name: None)
    with pytest.raises(tr.TranscriptionUnavailable, match="ffmpeg"):
        tr._prepare_for_api(big)


def test_small_audio_goes_to_the_api_as_is(tmp_path) -> None:
    small = tmp_path / "note.mp3"
    small.write_bytes(b"x" * 1000)
    assert tr._prepare_for_api(small) == ([small], None)
