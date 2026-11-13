"""Upload API — documents, audio and video.

Documents are parsed and indexed inside the request. Audio and video are
stored, answered with ``status: "processing"`` straight away, and transcribed
in the background — a one-hour recording takes minutes, far longer than a
request should stay open. The source row's sync status is the progress
indicator: running → idle (ready) or error (with the reason).
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiofiles
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user, require_role
from app.config import load_settings
from app.connectors.chunking import chunk_markdown, locate_chunks, CHUNK_SIZE, CHUNK_OVERLAP
from app.ingest.document_parser import DocumentParser
from app.ingest.transcription import (
    MEDIA_EXTENSIONS,
    TranscriptionUnavailable,
    get_transcriber,
    media_kind,
    transcript_chunks,
)
from app.models.schema import CustomEmbedding, DataSource, SourceType, SyncStatus, User

router = APIRouter(prefix="/api")

UPLOAD_DIR = Path(__file__).resolve().parent.parent.parent / "uploads"
ALLOWED_EXTENSIONS = {
    ".md", ".txt", ".pdf", ".csv", ".json", ".html", ".rst",
    ".docx", ".pptx", ".xlsx",
    ".jpg", ".jpeg", ".png", ".tiff", ".bmp", ".webp",
}
MAX_UPLOAD_SIZE = 50 * 1024 * 1024  # 50 MB for documents; media uses ingestion.transcription.max_upload_mb

logger = logging.getLogger(__name__)
_media_tasks: set[asyncio.Task[None]] = set()

_parser: DocumentParser | None = None


def _get_parser() -> DocumentParser:
    global _parser
    if _parser is None:
        settings = load_settings()
        _parser = DocumentParser(enable_ocr=settings.ingestion.enable_ocr)
    return _parser


class UploadedFileResponse(BaseModel):
    id: str
    name: str
    size: int
    content_type: str
    extension: str
    tags: list[str]
    uploaded_at: str
    document_count: int
    source_id: str
    # "ready" | "processing" | "error"
    status: str = "ready"
    error: str | None = None
    # "document" | "audio" | "video"
    kind: str = "document"
    duration_seconds: float | None = None


def _ensure_upload_dir() -> Path:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    return UPLOAD_DIR


def _extract_text(file_path: Path) -> str:
    parser = _get_parser()
    doc = parser.parse(file_path)
    return doc.text


@router.post("/uploads", status_code=status.HTTP_201_CREATED)
async def upload_file(
    request: Request,
    user: User = Depends(require_role("admin", "member")),
) -> UploadedFileResponse:
    """Accept a multipart file upload, store on disk, chunk, embed into custom_embeddings."""
    form = await request.form()
    file: UploadFile | None = form.get("file")  # type: ignore[assignment]
    if file is None or not file.filename:
        raise HTTPException(status_code=400, detail="No file provided")

    tags_raw = form.get("tags", "")
    tags = [t.strip() for t in str(tags_raw).split(",") if t.strip()] if tags_raw else []

    ext = Path(file.filename).suffix.lower()
    kind = media_kind(file.filename)
    transcription_cfg = request.app.state.settings.ingestion.transcription
    if kind is None and ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unsupported file type: {ext}. Documents: {', '.join(sorted(ALLOWED_EXTENSIONS))}. "
                f"Audio and video: {', '.join(sorted(MEDIA_EXTENSIONS))}."
            ),
        )
    max_size = MAX_UPLOAD_SIZE
    if kind is not None:
        # Fail before storing anything if transcription cannot run as configured.
        try:
            get_transcriber(transcription_cfg)
        except TranscriptionUnavailable as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        max_size = int(transcription_cfg.max_upload_mb) * 1024 * 1024

    upload_dir = _ensure_upload_dir()
    file_id = str(uuid.uuid4())
    safe_name = f"{file_id}{ext}"
    dest = upload_dir / safe_name

    size = 0
    try:
        async with aiofiles.open(dest, "wb") as out:
            while chunk := await file.read(64 * 1024):
                size += len(chunk)
                if size > max_size:
                    dest.unlink(missing_ok=True)
                    raise HTTPException(
                        status_code=413, detail=f"File too large (max {max_size // (1024 * 1024)} MB)",
                    )
                await out.write(chunk)
    finally:
        await file.close()

    db: AsyncSession = request.state.db

    source = DataSource(
        id=uuid.UUID(file_id),
        name=file.filename,
        type=SourceType.custom,
        # An upload is indexed as it arrives: uploading it is the decision to
        # index it, so it is recorded as approved by the person who did.
        approved_at=datetime.now(timezone.utc),
        approved_by=user.id,
        config={
            "upload": True,
            "original_name": file.filename,
            "stored_as": safe_name,
            "tags": tags,
            "size": size,
            "content_type": file.content_type or "application/octet-stream",
            "kind": kind or "document",
        },
        sync_status=SyncStatus.running if kind else SyncStatus.idle,
        sync_started_at=datetime.now(timezone.utc) if kind else None,
    )
    db.add(source)
    await db.flush()

    if kind is not None:
        await db.commit()
        _schedule_media_ingest(request.app, uuid.UUID(file_id))
        return UploadedFileResponse(
            id=file_id,
            name=file.filename,
            size=size,
            content_type=file.content_type or "application/octet-stream",
            extension=ext,
            tags=tags,
            uploaded_at=datetime.now(timezone.utc).isoformat(),
            document_count=0,
            source_id=file_id,
            status="processing",
            kind=kind,
        )

    # Parsing a large PDF takes seconds of CPU: off the event loop.
    text = await asyncio.to_thread(_extract_text, dest)
    located = locate_chunks(chunk_markdown(text, CHUNK_SIZE, CHUNK_OVERLAP))
    from app.ingest.enrich import TableDescriber

    describer = TableDescriber.from_settings(request.app.state.settings.ingestion, request.app.state.provider_registry)
    if describer is not None:
        located = [(await describer.enrich(chunk), where) for chunk, where in located]
    chunks = [chunk for chunk, _ in located]

    registry = request.app.state.provider_registry
    embed_provider = registry.get_embed_provider()

    batch_size = 32
    all_embeddings: list[list[float]] = []
    for i in range(0, len(chunks), batch_size):
        batch = chunks[i : i + batch_size]
        vecs = await embed_provider.embed(batch)
        all_embeddings.extend(vecs)

    for i, ((chunk_text, where), vec) in enumerate(zip(located, all_embeddings)):
        row = CustomEmbedding(
            source_id=uuid.UUID(file_id),
            source_ref=f"upload://{file.filename}",
            content=chunk_text,
            embedding=vec,
            raw_summary=f"{file.filename} (chunk {i + 1}/{len(chunks)})",
            metadata_={
                "type": "upload",
                "original_name": file.filename,
                **where,
                "chunk_index": i,
                "total_chunks": len(chunks),
                "tags": tags,
            },
        )
        db.add(row)

    await db.commit()
    await _invalidate_answers()

    return UploadedFileResponse(
        id=file_id,
        name=file.filename,
        size=size,
        content_type=file.content_type or "application/octet-stream",
        extension=ext,
        tags=tags,
        uploaded_at=datetime.now(timezone.utc).isoformat(),
        document_count=len(chunks),
        source_id=file_id,
    )


@router.get("/uploads")
async def list_uploads(
    request: Request,
    user: User = Depends(get_current_user),
) -> list[UploadedFileResponse]:
    """List all uploaded files."""
    db: AsyncSession = request.state.db
    result = await db.execute(
        select(DataSource)
        .where(DataSource.type == SourceType.custom)
        .order_by(DataSource.last_sync_at.desc().nulls_last())
    )
    sources = result.scalars().all()

    from app.access import read_scope
    readable = await (await read_scope(db, user, request.app.state.settings)).readable_source_ids(db)

    responses = []
    for s in sources:
        cfg = s.config or {}
        if not cfg.get("upload"):
            continue
        if readable is not None and s.id not in readable:
            continue

        doc_count_result = await db.execute(
            select(func.count(CustomEmbedding.id)).where(CustomEmbedding.source_id == s.id)
        )
        doc_count = doc_count_result.scalar() or 0

        state = "ready"
        if s.sync_status == SyncStatus.running:
            state = "processing"
        elif s.sync_status == SyncStatus.error:
            state = "error"

        responses.append(UploadedFileResponse(
            status=state,
            error=s.last_error if state == "error" else None,
            kind=cfg.get("kind", "document"),
            duration_seconds=cfg.get("duration_seconds"),
            id=str(s.id),
            name=cfg.get("original_name", s.name),
            size=cfg.get("size", 0),
            content_type=cfg.get("content_type", "application/octet-stream"),
            extension=Path(cfg.get("original_name", "")).suffix.lower(),
            tags=cfg.get("tags", []),
            uploaded_at=(s.last_sync_at or s.last_sync_at or datetime.now(timezone.utc)).isoformat()
            if s.last_sync_at
            else datetime.now(timezone.utc).isoformat(),
            document_count=doc_count,
            source_id=str(s.id),
        ))

    return responses


@router.delete("/uploads/{upload_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_upload(
    upload_id: str,
    request: Request,
    user: User = Depends(require_role("admin", "member")),
) -> None:
    """Delete an uploaded file and its embeddings."""
    db: AsyncSession = request.state.db
    from app.access import read_scope
    if not await (await read_scope(db, user, request.app.state.settings)).can_touch_source(db, uuid.UUID(upload_id)):
        raise HTTPException(status_code=404, detail="Upload not found")
    uid = uuid.UUID(upload_id)

    result = await db.execute(select(DataSource).where(DataSource.id == uid))
    source = result.scalar_one_or_none()
    if source is None:
        raise HTTPException(status_code=404, detail="Upload not found")

    cfg = source.config or {}
    if not cfg.get("upload"):
        raise HTTPException(status_code=404, detail="Not an uploaded file")

    stored_as = cfg.get("stored_as", "")
    if stored_as:
        file_path = UPLOAD_DIR / stored_as
        file_path.unlink(missing_ok=True)

    await db.execute(
        delete(CustomEmbedding).where(CustomEmbedding.source_id == uid)
    )
    await db.delete(source)
    await db.commit()
    await _invalidate_answers()


# ---------------------------------------------------------------------------
# Audio / video: transcribe in the background
# ---------------------------------------------------------------------------

async def _invalidate_answers() -> None:
    """New or removed content: cached answers for the all-projects scope are stale."""
    try:
        from app import cache
        await cache.bump_project_generation([])
    except Exception:
        logger.debug("answer-cache invalidation failed", exc_info=True)


def _schedule_media_ingest(app: Any, source_id: uuid.UUID) -> None:
    task = asyncio.get_running_loop().create_task(ingest_media(app, source_id))
    _media_tasks.add(task)
    task.add_done_callback(_media_tasks.discard)


async def ingest_media(app: Any, source_id: uuid.UUID) -> None:
    """Transcribe a stored media upload and index the transcript.

    Runs outside any request with its own sessions. Whatever happens, the
    source ends in ``idle`` (ready) or ``error`` with a message a person can
    act on — never stuck in ``running``.
    """
    session_factory = app.state.session_factory
    settings = app.state.settings

    async with session_factory() as db:
        source = await db.get(DataSource, source_id)
        if source is None:
            return
        cfg = dict(source.config or {})
    name = cfg.get("original_name", "recording")
    path = UPLOAD_DIR / cfg.get("stored_as", "")

    try:
        if not path.is_file():
            raise RuntimeError("The uploaded file is no longer on disk — upload it again.")
        transcriber = get_transcriber(settings.ingestion.transcription)
        logger.info("Transcribing %s with the %s transcriber", name, transcriber.name)
        transcript = await transcriber.transcribe(path)
        chunks = transcript_chunks(transcript)
        if not chunks:
            raise RuntimeError("No speech was found in this file.")

        embed_provider = app.state.provider_registry.get_embed_provider()
        vectors: list[list[float]] = []
        for i in range(0, len(chunks), 32):
            vectors.extend(await embed_provider.embed([c.text for c in chunks[i:i + 32]]))

        async with session_factory() as db:
            await db.execute(delete(CustomEmbedding).where(CustomEmbedding.source_id == source_id))
            for i, (chunk, vec) in enumerate(zip(chunks, vectors)):
                db.add(CustomEmbedding(
                    source_id=source_id,
                    # #t=<seconds> is the standard media-fragment form: players jump to it.
                    source_ref=f"upload://{name}#t={int(chunk.start)}",
                    content=chunk.text,
                    embedding=vec,
                    raw_summary=f"{name} (transcript {i + 1}/{len(chunks)})",
                    metadata_={
                        "type": "transcript",
                        "media_kind": cfg.get("kind", "audio"),
                        "original_name": name,
                        "start_seconds": round(chunk.start, 1),
                        "end_seconds": round(chunk.end, 1),
                        "language": transcript.language,
                        "chunk_index": i,
                        "total_chunks": len(chunks),
                        "tags": cfg.get("tags", []),
                    },
                ))
            source = await db.get(DataSource, source_id)
            if source is None:  # deleted while we were transcribing
                await db.rollback()
                return
            source.config = {**cfg, "duration_seconds": round(transcript.duration, 1), "language": transcript.language}
            source.sync_status = SyncStatus.idle
            source.last_error = None
            source.last_sync_at = datetime.now(timezone.utc)
            await db.commit()
        await _invalidate_answers()
        logger.info("Transcribed %s: %.0fs of audio, %d chunks", name, transcript.duration, len(chunks))
    except Exception as exc:
        logger.warning("Transcription of %s failed: %s", name, exc, exc_info=not isinstance(exc, (TranscriptionUnavailable, RuntimeError)))
        try:
            async with session_factory() as db:
                source = await db.get(DataSource, source_id)
                if source is not None:
                    source.sync_status = SyncStatus.error
                    source.last_error = str(exc)[:500]
                    await db.commit()
        except Exception:
            logger.exception("Could not record the transcription failure for %s", name)


@router.post("/uploads/{upload_id}/reprocess")
async def reprocess_upload(
    upload_id: str,
    request: Request,
    user: User = Depends(require_role("admin", "member")),
) -> dict[str, str]:
    """Transcribe an audio / video upload again (after an error, or a model change)."""
    db: AsyncSession = request.state.db
    from app.access import read_scope
    if not await (await read_scope(db, user, request.app.state.settings)).can_touch_source(db, uuid.UUID(upload_id)):
        raise HTTPException(status_code=404, detail="Upload not found")
    source = await db.get(DataSource, uuid.UUID(upload_id))
    cfg = (source.config or {}) if source else {}
    if source is None or not cfg.get("upload") or cfg.get("kind") not in ("audio", "video"):
        raise HTTPException(status_code=404, detail="Not an audio or video upload")
    if source.sync_status == SyncStatus.running:
        raise HTTPException(status_code=409, detail="This file is already being transcribed")
    try:
        get_transcriber(request.app.state.settings.ingestion.transcription)
    except TranscriptionUnavailable as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    source.sync_status = SyncStatus.running
    source.sync_started_at = datetime.now(timezone.utc)
    source.last_error = None
    await db.commit()
    _schedule_media_ingest(request.app, source.id)
    return {"status": "processing"}
