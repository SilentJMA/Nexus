"""Upload Documents API — file upload, listing, deletion, and auto-ingestion."""

from __future__ import annotations

import hashlib
import shutil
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
from app.connectors.chunking import chunk_markdown, CHUNK_SIZE, CHUNK_OVERLAP
from app.ingest.document_parser import DocumentParser
from app.models.schema import CustomEmbedding, DataSource, SourceType, SyncStatus, User

router = APIRouter(prefix="/api")

UPLOAD_DIR = Path(__file__).resolve().parent.parent.parent / "uploads"
ALLOWED_EXTENSIONS = {
    ".md", ".txt", ".pdf", ".csv", ".json", ".html", ".rst",
    ".docx", ".pptx", ".xlsx",
    ".jpg", ".jpeg", ".png", ".tiff", ".bmp", ".webp",
}
MAX_UPLOAD_SIZE = 50 * 1024 * 1024  # 50 MB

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
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type: {ext}. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    upload_dir = _ensure_upload_dir()
    file_id = str(uuid.uuid4())
    safe_name = f"{file_id}{ext}"
    dest = upload_dir / safe_name

    size = 0
    async with aiofiles.open(dest, "wb") as out:
        while chunk := await file.read(64 * 1024):
            size += len(chunk)
            if size > MAX_UPLOAD_SIZE:
                dest.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="File too large (max 50 MB)")
            await out.write(chunk)

    db: AsyncSession = request.state.db

    source = DataSource(
        id=uuid.UUID(file_id),
        name=file.filename,
        type=SourceType.custom,
        config={
            "upload": True,
            "original_name": file.filename,
            "stored_as": safe_name,
            "tags": tags,
            "size": size,
            "content_type": file.content_type or "application/octet-stream",
        },
        sync_status=SyncStatus.idle,
    )
    db.add(source)
    await db.flush()

    text = _extract_text(dest)
    chunks = chunk_markdown(text, CHUNK_SIZE, CHUNK_OVERLAP)

    registry = request.app.state.provider_registry
    embed_provider = registry.get_embed_provider()

    batch_size = 32
    all_embeddings: list[list[float]] = []
    for i in range(0, len(chunks), batch_size):
        batch = chunks[i : i + batch_size]
        vecs = await embed_provider.embed(batch)
        all_embeddings.extend(vecs)

    for i, (chunk_text, vec) in enumerate(zip(chunks, all_embeddings)):
        row = CustomEmbedding(
            source_id=uuid.UUID(file_id),
            source_ref=f"upload://{file.filename}",
            content=chunk_text,
            embedding=vec,
            raw_summary=f"{file.filename} (chunk {i + 1}/{len(chunks)})",
            metadata_={
                "type": "upload",
                "original_name": file.filename,
                "chunk_index": i,
                "total_chunks": len(chunks),
                "tags": tags,
            },
        )
        db.add(row)

    await db.commit()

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

    responses = []
    for s in sources:
        cfg = s.config or {}
        if not cfg.get("upload"):
            continue

        doc_count_result = await db.execute(
            select(func.count(CustomEmbedding.id)).where(CustomEmbedding.source_id == s.id)
        )
        doc_count = doc_count_result.scalar() or 0

        responses.append(UploadedFileResponse(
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
