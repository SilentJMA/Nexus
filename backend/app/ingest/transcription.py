"""Speech-to-text for uploaded audio and video.

Interface:

- ``get_transcriber(cfg)`` → a ``Transcriber``
- ``await transcriber.transcribe(path)`` → ``Transcript`` (timed segments)
- ``transcript_chunks(transcript)`` → searchable chunks that keep their timestamps

Two adapters sit behind the same seam:

- ``local`` — faster-whisper, on this machine. No key, nothing leaves the box.
  Decodes audio *and* video containers itself, so no ffmpeg binary is needed.
- ``openai`` — any OpenAI-compatible ``/audio/transcriptions`` endpoint. Those
  cap uploads at 25 MB, so larger files are first reduced to a small mono audio
  track and split, which does need ffmpeg.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

logger = logging.getLogger(__name__)

AUDIO_EXTENSIONS = frozenset({".mp3", ".wav", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".flac", ".wma", ".aiff", ".aif"})
VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".mpeg", ".mpg", ".wmv"})
MEDIA_EXTENSIONS = AUDIO_EXTENSIONS | VIDEO_EXTENSIONS

# OpenAI-compatible endpoints reject uploads above 25 MB.
_API_MAX_BYTES = 24 * 1024 * 1024
_API_PART_SECONDS = 20 * 60


def media_kind(path_or_name: str | Path) -> str | None:
    """'audio', 'video', or None for anything that is not media."""
    ext = Path(str(path_or_name)).suffix.lower()
    if ext in AUDIO_EXTENSIONS:
        return "audio"
    if ext in VIDEO_EXTENSIONS:
        return "video"
    return None


class TranscriptionUnavailable(RuntimeError):
    """Transcription cannot run as configured. The message says how to fix it."""


@dataclass(slots=True)
class Segment:
    start: float
    end: float
    text: str


@dataclass(slots=True)
class Transcript:
    segments: list[Segment] = field(default_factory=list)
    language: str = ""
    duration: float = 0.0

    @property
    def text(self) -> str:
        return " ".join(s.text for s in self.segments).strip()


@dataclass(slots=True)
class TranscriptChunk:
    text: str  # starts with a [hh:mm:ss] marker so answers can cite the moment
    start: float
    end: float


class Transcriber(Protocol):
    name: str

    async def transcribe(self, path: Path) -> Transcript: ...


def format_timestamp(seconds: float) -> str:
    total = max(0, int(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:d}:{s:02d}"


def transcript_chunks(transcript: Transcript, *, target_chars: int = 1200) -> list[TranscriptChunk]:
    """Group consecutive segments into chunks of roughly ``target_chars``.

    Chunks break only between segments (never mid-sentence as the model heard
    it), and each carries the time span it covers.
    """
    chunks: list[TranscriptChunk] = []
    buf: list[Segment] = []
    size = 0

    def flush() -> None:
        nonlocal buf, size
        if not buf:
            return
        body = " ".join(s.text.strip() for s in buf if s.text.strip())
        if body:
            chunks.append(TranscriptChunk(
                text=f"[{format_timestamp(buf[0].start)}] {body}",
                start=buf[0].start,
                end=buf[-1].end,
            ))
        buf, size = [], 0

    for seg in transcript.segments:
        text = seg.text.strip()
        if not text:
            continue
        if buf and size + len(text) > target_chars:
            flush()
        buf.append(seg)
        size += len(text) + 1
    flush()
    return chunks


# ---------------------------------------------------------------------------
# Local: faster-whisper
# ---------------------------------------------------------------------------

class LocalWhisperTranscriber:
    name = "local"

    def __init__(self, model: str = "base", language: str = "", device: str = "auto", compute_type: str = "default") -> None:
        self._model_name = model or "base"
        self._language = language or None
        self._device = device
        self._compute_type = compute_type
        self._model: Any | None = None
        self._lock = asyncio.Lock()  # one transcription at a time: it saturates the CPU

    def _load(self) -> Any:
        if self._model is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise TranscriptionUnavailable(
                    "Local transcription needs the faster-whisper package: "
                    "pip install faster-whisper (or set ingestion.transcription.provider: openai)."
                ) from exc
            logger.info("Loading speech model '%s' (downloaded on first use)", self._model_name)
            self._model = WhisperModel(self._model_name, device=self._device, compute_type=self._compute_type)
        return self._model

    def _run(self, path: Path) -> Transcript:
        model = self._load()
        try:
            segments, info = model.transcribe(str(path), language=self._language, vad_filter=True)
            out = [Segment(float(s.start), float(s.end), s.text.strip()) for s in segments]
        except TranscriptionUnavailable:
            raise
        except Exception as exc:
            # Decoder errors name internal paths and codes; say what it means instead.
            raise RuntimeError(
                "This file could not be read as audio or video — it may be damaged, "
                "have no audio track, or use an unsupported format."
            ) from exc
        return Transcript(out, getattr(info, "language", "") or "", float(getattr(info, "duration", 0.0) or 0.0))

    async def transcribe(self, path: Path) -> Transcript:
        async with self._lock:
            return await asyncio.to_thread(self._run, path)


# ---------------------------------------------------------------------------
# Hosted: OpenAI-compatible /audio/transcriptions
# ---------------------------------------------------------------------------

class OpenAITranscriber:
    name = "openai"

    def __init__(self, model: str = "whisper-1", api_key: str = "", base_url: str = "", language: str = "") -> None:
        self._model = model or "whisper-1"
        self._api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        self._base_url = (base_url or "https://api.openai.com/v1").rstrip("/")
        self._language = language
        if not self._api_key and "api.openai.com" in self._base_url:
            raise TranscriptionUnavailable(
                "Hosted transcription needs an API key: set OPENAI_API_KEY in .env "
                "(or ingestion.transcription.provider: local to transcribe on this machine)."
            )

    async def transcribe(self, path: Path) -> Transcript:
        parts, tmp = await asyncio.to_thread(_prepare_for_api, path)
        try:
            transcript = Transcript()
            offset = 0.0
            for part in parts:
                piece = await self._transcribe_one(part)
                for seg in piece.segments:
                    transcript.segments.append(Segment(seg.start + offset, seg.end + offset, seg.text))
                transcript.language = transcript.language or piece.language
                offset += piece.duration or (piece.segments[-1].end if piece.segments else 0.0)
            transcript.duration = offset
            return transcript
        finally:
            if tmp is not None:
                shutil.rmtree(tmp, ignore_errors=True)

    async def _transcribe_one(self, path: Path) -> Transcript:
        import httpx

        from app.net import RetryingTransport

        data = {"model": self._model, "response_format": "verbose_json"}
        if self._language:
            data["language"] = self._language
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        async with httpx.AsyncClient(timeout=httpx.Timeout(600.0, connect=15.0), transport=RetryingTransport()) as client:
            with open(path, "rb") as fh:
                resp = await client.post(
                    f"{self._base_url}/audio/transcriptions",
                    headers=headers, data=data, files={"file": (path.name, fh)},
                )
        if resp.status_code >= 400:
            raise RuntimeError(f"Transcription service returned HTTP {resp.status_code}: {resp.text[:200]}")
        return parse_api_response(resp.json())


def parse_api_response(body: dict[str, Any]) -> Transcript:
    """Normalise a verbose_json (segments) or plain (text only) response."""
    segments = [
        Segment(float(s.get("start", 0.0)), float(s.get("end", 0.0)), str(s.get("text", "")).strip())
        for s in body.get("segments") or []
        if str(s.get("text", "")).strip()
    ]
    duration = float(body.get("duration") or (segments[-1].end if segments else 0.0))
    if not segments and str(body.get("text", "")).strip():
        # Models that return no timings: one segment covering the whole file.
        segments = [Segment(0.0, duration, str(body["text"]).strip())]
    return Transcript(segments, str(body.get("language") or ""), duration)


def _prepare_for_api(path: Path) -> tuple[list[Path], Path | None]:
    """Return the file(s) to upload and a temp dir to clean up afterwards."""
    if path.stat().st_size <= _API_MAX_BYTES and media_kind(path) == "audio":
        return [path], None
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        if path.stat().st_size <= _API_MAX_BYTES:
            return [path], None  # small video: most endpoints accept mp4 / webm directly
        raise TranscriptionUnavailable(
            "This file is larger than the 25 MB the transcription service accepts, and ffmpeg "
            "is needed to split it. Install ffmpeg (brew install ffmpeg / apt-get install ffmpeg / "
            "winget install ffmpeg), or set ingestion.transcription.provider: local."
        )
    tmp = Path(tempfile.mkdtemp(prefix="nexus-audio-"))
    # Mono 16 kHz at 32 kbit/s: speech stays intelligible, 20 minutes is ~5 MB.
    cmd = [
        ffmpeg, "-nostdin", "-loglevel", "error", "-y", "-i", str(path),
        "-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k",
        "-f", "segment", "-segment_time", str(_API_PART_SECONDS), str(tmp / "part_%04d.mp3"),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    parts = sorted(tmp.glob("part_*.mp3"))
    if result.returncode != 0 or not parts:
        shutil.rmtree(tmp, ignore_errors=True)
        raise RuntimeError(f"Could not read the audio track: {result.stderr.strip()[:200] or 'no audio stream found'}")
    return parts, tmp


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

_instances: dict[tuple, Transcriber] = {}


def get_transcriber(cfg: Any) -> Transcriber:
    """The transcriber for an ``ingestion.transcription`` config block (cached)."""
    if not getattr(cfg, "enabled", True):
        raise TranscriptionUnavailable(
            "Audio and video ingestion is switched off (ingestion.transcription.enabled)."
        )
    provider = (cfg.provider or "local").lower()
    key = (provider, cfg.model, cfg.base_url, cfg.language)
    if key not in _instances:
        if provider == "local":
            _instances[key] = LocalWhisperTranscriber(cfg.model, cfg.language)
        elif provider in ("openai", "openai_compatible"):
            _instances[key] = OpenAITranscriber(cfg.model, cfg.api_key, cfg.base_url, cfg.language)
        else:
            raise TranscriptionUnavailable(
                f"Unknown transcription provider '{cfg.provider}'. Use 'local' or 'openai'."
            )
    return _instances[key]
