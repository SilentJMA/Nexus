"""API route definitions."""

from __future__ import annotations

import json
import logging
import time
from typing import TYPE_CHECKING, Any
from uuid import UUID

if TYPE_CHECKING:
    from app.sync.scheduler import SyncScheduler

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, text, union_all, update
from sqlalchemy.ext.asyncio import AsyncSession
import yaml
from pathlib import Path

from app import cache as answer_cache
from app.api.auth import get_current_user, require_role, _hash_key
from app.api.ratelimit import check_rate_limit, check_token_budget, track_token_usage, get_usage_stats
from app.models.schema import (
    ApiKey,
    AuditLog,
    CodeEmbedding,
    Conversation,
    ConversationMessage,
    CustomEmbedding,
    DataSource,
    Invitation,
    InviteStatus,
    Project,
    ProjectMember,
    ProjectSource,
    SlackEmbedding,
    SourceType,
    SyncStatus,
    UserRole,
    User,
    WikiEmbedding,
)

router = APIRouter(prefix="/api")

_EMBEDDING_TABLES = [SlackEmbedding, CodeEmbedding, WikiEmbedding, CustomEmbedding]


async def _document_count(db: AsyncSession, source_id: UUID) -> int:
    """Count documents across all embedding tables for a given source."""
    total = 0
    for tbl in _EMBEDDING_TABLES:
        result = await db.execute(
            select(func.count(tbl.id)).where(tbl.source_id == source_id)
        )
        total += result.scalar() or 0
    return total


async def _source_project_ids(db: AsyncSession, source_id: UUID) -> list[str]:
    """Return project IDs linked to a source."""
    result = await db.execute(
        select(ProjectSource.project_id).where(ProjectSource.source_id == source_id)
    )
    return [str(r) for r in result.scalars().all()]


async def _total_documents(db: AsyncSession) -> int:
    """Count all documents across all embedding tables."""
    total = 0
    for tbl in _EMBEDDING_TABLES:
        result = await db.execute(select(func.count(tbl.id)))
        total += result.scalar() or 0
    return total


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------

class QueryRequest(BaseModel):
    query: str
    project_ids: list[str] = Field(default_factory=list)
    conversation_id: str | None = None
    tools: list[str] | None = None
    max_results: int = Field(default=10, ge=1, le=50)


class ConversationSummary(BaseModel):
    id: str
    title: str
    project_ids: list[str]
    message_count: int
    created_at: str
    updated_at: str


class ConversationMessageResponse(BaseModel):
    id: str
    role: str
    content: str
    citations: list[dict[str, Any]]
    created_at: str


class ConversationDetail(ConversationSummary):
    messages: list[ConversationMessageResponse]


class SourceCreateRequest(BaseModel):
    name: str
    type: SourceType
    config: dict[str, Any] = Field(default_factory=dict)
    sync_schedule: str | None = None


class SourceUpdateRequest(BaseModel):
    name: str | None = None
    config: dict[str, Any] | None = None
    sync_schedule: str | None = None


class ProjectCreateRequest(BaseModel):
    name: str
    description: str = ""


class ProjectUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None


class SourceResponse(BaseModel):
    id: str
    name: str
    type: str
    config: dict[str, Any] = Field(default_factory=dict)
    sync_status: str
    sync_schedule: str | None
    last_sync_at: str | None
    last_error: str | None
    document_count: int
    project_ids: list[str] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class ProjectResponse(BaseModel):
    id: str
    name: str
    description: str
    created_at: str
    member_count: int
    source_count: int

    model_config = {"from_attributes": True}


class DashboardStatsResponse(BaseModel):
    total_sources: int
    total_documents: int
    total_projects: int
    source_health: list[dict[str, Any]]


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@router.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Dashboard stats
# ---------------------------------------------------------------------------

@router.get("/stats")
async def dashboard_stats(
    request: Request,
    user: User = Depends(get_current_user),
) -> DashboardStatsResponse:
    db: AsyncSession = request.state.db

    source_result = await db.execute(select(DataSource))
    sources = source_result.scalars().all()

    project_count_result = await db.execute(select(func.count(Project.id)))
    project_count = project_count_result.scalar() or 0

    source_health = []
    for s in sources:
        source_health.append({
            "id": str(s.id),
            "name": s.name,
            "type": s.type.value,
            "status": "healthy" if s.sync_status == SyncStatus.idle else (
                "error" if s.sync_status == SyncStatus.error else "warning"
            ),
            "last_sync_at": s.last_sync_at.isoformat() if s.last_sync_at else None,
        })

    total_docs = await _total_documents(db)

    return DashboardStatsResponse(
        total_sources=len(sources),
        total_documents=total_docs,
        total_projects=project_count,
        source_health=source_health,
    )


# ---------------------------------------------------------------------------
# Query (SSE streaming)
# ---------------------------------------------------------------------------

@router.post("/query")
async def query(
    body: QueryRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> StreamingResponse:
    """Execute the planner + executor + synthesis pipeline, streaming results via SSE."""
    await check_rate_limit(request, str(user.id))
    await check_token_budget(request, str(user.id), user.role.value if hasattr(user.role, 'value') else str(user.role))

    pipeline = request.app.state.search_pipeline
    db: AsyncSession = request.state.db

    conversation: Conversation | None = None
    if body.conversation_id:
        result = await db.execute(
            select(Conversation).where(
                Conversation.id == UUID(body.conversation_id),
                Conversation.user_id == user.id,
            )
        )
        conversation = result.scalar_one_or_none()
    if conversation is None:
        conversation = Conversation(
            user_id=user.id,
            title=body.query.strip()[:80] or "New conversation",
            project_ids=body.project_ids,
        )
        db.add(conversation)
        await db.flush()

    history_result = await db.execute(
        select(ConversationMessage)
        .where(ConversationMessage.conversation_id == conversation.id)
        .order_by(ConversationMessage.created_at.desc())
        .limit(HISTORY_TURNS * 2)
    )
    history = list(reversed(history_result.scalars().all()))

    db.add(ConversationMessage(conversation_id=conversation.id, role="user", content=body.query))
    await db.commit()
    conversation_id = str(conversation.id)

    async def _persist(answer_text: str, citations: list[dict[str, Any]]) -> None:
        try:
            db.add(ConversationMessage(
                conversation_id=conversation.id,
                role="assistant",
                content=answer_text,
                citations=citations,
            ))
            await db.execute(
                update(Conversation)
                .where(Conversation.id == conversation.id)
                .values(updated_at=func.now())
            )
            await db.commit()
        except Exception:
            logger.exception("Failed to persist assistant message")

    async def _stream():
        t_request = time.perf_counter()
        yield _sse_event("conversation", {"id": conversation_id, "title": conversation.title})

        # Opt-in semantic answer cache (wayfinder ticket 007): only first-turn queries
        # whose every project is opted in are eligible; follow-ups depend on history.
        ac_cfg = request.app.state.settings.search.answer_cache
        ac_scope: str | None = None
        ac_vec: list[float] | None = None
        if (
            ac_cfg.enabled
            and not history
            and body.project_ids
            and all(p in ac_cfg.project_ids for p in body.project_ids)
        ):
            try:
                registry = request.app.state.provider_registry
                ac_vec = await pipeline.embed_query(body.query)
                ac_scope = await answer_cache.answer_scope_key(registry.embed_model_id(), body.project_ids)
                hit = await answer_cache.find_answer(ac_scope, ac_vec, ac_cfg.similarity_threshold)
            except Exception:
                logger.debug("answer cache lookup failed", exc_info=True)
                hit = None
            if hit is not None:
                cached_evidence = hit.get("citations") or []
                yield _sse_event("status", {"stage": "cached", "similarity": round(hit["similarity"], 4)})
                yield _sse_event("evidence", {"items": cached_evidence})
                try:
                    await _record_audit(
                        db, user.id, "query", f"conversations/{conversation_id}",
                        {"query": body.query, "project_ids": body.project_ids,
                         "results": len(cached_evidence), "cached": True},
                    )
                    await db.commit()
                except Exception:
                    logger.exception("Failed to record query audit entry")
                yield _sse_event("token", {"text": hit["answer"]})
                yield _sse_event("done", {"cached": True})
                logger.info(
                    "synthesis timings: answer-cache hit similarity=%.4f total=%.2fs",
                    hit["similarity"], time.perf_counter() - t_request,
                )
                await _persist(hit["answer"], cached_evidence)
                return

        yield _sse_event("status", {"stage": "planning"})

        tools = body.tools
        yield _sse_event("status", {"stage": "searching", "tools": tools or []})

        results = await pipeline.search(
            query=body.query,
            project_ids=body.project_ids,
            tools=tools,
        )

        evidence = [
            {
                "content": r.content,
                "source_url": r.source_url,
                "source_type": r.source_type,
                "source_name": r.source_name,
                "score": r.score,
            }
            for r in results[: body.max_results]
        ]
        yield _sse_event("evidence", {"items": evidence})

        try:
            await _record_audit(
                db, user.id, "query", f"conversations/{conversation_id}",
                {"query": body.query, "project_ids": body.project_ids, "results": len(evidence)},
            )
            await db.commit()
        except Exception:
            logger.exception("Failed to record query audit entry")

        yield _sse_event("status", {"stage": "synthesizing"})

        answer_parts: list[str] = []
        t_synth = time.perf_counter()
        t_first: float | None = None
        evidence_chars = 0
        try:
            synthesizer = request.app.state.provider_registry.get_synthesize_provider()
            search_cfg = request.app.state.settings.search

            messages: list[dict[str, str]] = [{"role": "system", "content": SYNTHESIS_PROMPT}]
            for m in history:
                messages.append({"role": m.role, "content": m.content})

            if evidence:
                # The LLM sees a size-capped view of the evidence; the UI and stored
                # citations keep the full content.
                numbered = _shape_evidence(
                    evidence,
                    per_item=search_cfg.synthesis_max_chars_per_item,
                    total=search_cfg.synthesis_max_total_chars,
                )
                evidence_chars = len(numbered)
                user_content = f"Evidence:\n{numbered}\n\nQuestion: {body.query}"
            else:
                user_content = (
                    f"Question: {body.query}\n\n(No matching documents were found in the selected projects.)"
                )
            messages.append({"role": "user", "content": user_content})

            async for chunk in synthesizer.complete(messages):
                if t_first is None:
                    t_first = time.perf_counter()
                answer_parts.append(chunk)
                yield _sse_event("token", {"text": chunk})

            yield _sse_event("done", {})

            if ac_scope is not None and ac_vec is not None and evidence and answer_parts:
                try:
                    await answer_cache.store_answer(
                        ac_scope, ac_vec,
                        query=body.query,
                        answer="".join(answer_parts),
                        citations=evidence,
                        ttl=ac_cfg.ttl_seconds,
                        max_entries=ac_cfg.max_entries_per_scope,
                    )
                except Exception:
                    logger.debug("answer cache store failed", exc_info=True)
        except Exception as exc:
            yield _sse_event("error", {"message": str(exc)})
        finally:
            t_done = time.perf_counter()
            logger.info(
                "synthesis timings: ttft=%.2fs stream=%.2fs total=%.2fs evidence_items=%d evidence_chars=%d answer_chars=%d",
                (t_first - t_synth) if t_first else -1.0,
                t_done - t_synth,
                t_done - t_request,
                len(evidence), evidence_chars, sum(len(p) for p in answer_parts),
            )

        await _persist("".join(answer_parts), evidence)

    return StreamingResponse(
        _stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _sse_event(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _clip(text_: str, limit: int) -> str:
    """Cut ``text_`` to at most ``limit`` chars, preferring a whitespace boundary."""
    if limit <= 0:
        return ""
    if len(text_) <= limit:
        return text_
    cut = text_.rfind(" ", int(limit * 0.6), limit)
    if cut == -1:
        cut = limit
    return text_[:cut].rstrip() + " …"


def _shape_evidence(evidence: list[dict[str, Any]], *, per_item: int, total: int) -> str:
    """Render the numbered evidence block sent to the synthesizer within a size budget.

    Each item is capped at ``per_item`` chars and the whole block at ``total`` chars.
    Numbering matches the ``evidence`` list so citations stay valid; items that do not
    fit are listed by header only so the model knows they exist but has no text for
    them (and therefore cannot cite them for content).
    """
    parts: list[str] = []
    used = 0
    for i, e in enumerate(evidence):
        header = f"[{i + 1}] {e['source_name']} — {e['source_url']}"
        remaining = total - used - len(header) - 1
        if remaining <= 0:
            parts.append(f"{header}\n(omitted for length)")
            continue
        content = _clip(e["content"], min(per_item, remaining))
        used += len(header) + 1 + len(content)
        parts.append(f"{header}\n{content}")
    return "\n\n".join(parts)


logger = logging.getLogger(__name__)

HISTORY_TURNS = 6

# The synthesis system prompt lives in its own module: it is the cacheable stable
# prefix of every synthesis request and must stay query-independent.
from app.synthesis_prompt import SYNTHESIS_PROMPT  # noqa: E402


# ---------------------------------------------------------------------------
# Conversations
# ---------------------------------------------------------------------------

def _conversation_summary(c: Conversation, count: int) -> ConversationSummary:
    return ConversationSummary(
        id=str(c.id),
        title=c.title,
        project_ids=list(c.project_ids or []),
        message_count=count,
        created_at=c.created_at.isoformat() if c.created_at else "",
        updated_at=c.updated_at.isoformat() if c.updated_at else "",
    )


@router.get("/conversations")
async def list_conversations(
    request: Request,
    user: User = Depends(get_current_user),
    limit: int = 50,
) -> list[ConversationSummary]:
    db: AsyncSession = request.state.db
    count_sub = (
        select(func.count(ConversationMessage.id))
        .where(ConversationMessage.conversation_id == Conversation.id)
        .scalar_subquery()
    )
    result = await db.execute(
        select(Conversation, count_sub)
        .where(Conversation.user_id == user.id)
        .order_by(Conversation.updated_at.desc())
        .limit(min(limit, 200))
    )
    return [_conversation_summary(c, n or 0) for c, n in result.all()]


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: UUID,
    request: Request,
    user: User = Depends(get_current_user),
) -> ConversationDetail:
    db: AsyncSession = request.state.db
    result = await db.execute(
        select(Conversation).where(Conversation.id == conversation_id, Conversation.user_id == user.id)
    )
    conv = result.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    msgs_result = await db.execute(
        select(ConversationMessage)
        .where(ConversationMessage.conversation_id == conv.id)
        .order_by(ConversationMessage.created_at)
    )
    msgs = msgs_result.scalars().all()
    summary = _conversation_summary(conv, len(msgs))
    return ConversationDetail(
        **summary.model_dump(),
        messages=[
            ConversationMessageResponse(
                id=str(m.id),
                role=m.role,
                content=m.content,
                citations=list(m.citations or []),
                created_at=m.created_at.isoformat() if m.created_at else "",
            )
            for m in msgs
        ],
    )


class ConversationRenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=256)


@router.patch("/conversations/{conversation_id}")
async def rename_conversation(
    conversation_id: UUID,
    body: ConversationRenameRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> ConversationSummary:
    db: AsyncSession = request.state.db
    result = await db.execute(
        select(Conversation).where(Conversation.id == conversation_id, Conversation.user_id == user.id)
    )
    conv = result.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    conv.title = body.title.strip()
    await db.commit()
    count = await db.scalar(
        select(func.count(ConversationMessage.id)).where(ConversationMessage.conversation_id == conv.id)
    )
    return _conversation_summary(conv, count or 0)


# ---------------------------------------------------------------------------
# Current user
# ---------------------------------------------------------------------------

class MeResponse(BaseModel):
    id: str
    email: str
    name: str
    role: str
    created_at: str
    preferences: dict[str, Any]


class MeUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=256)
    preferences: dict[str, Any] | None = None


def _me_response(user: User) -> MeResponse:
    return MeResponse(
        id=str(user.id),
        email=user.email,
        name=user.name,
        role=user.role.value if hasattr(user.role, "value") else str(user.role),
        created_at=user.created_at.isoformat() if user.created_at else "",
        preferences=dict(user.preferences or {}),
    )


@router.get("/me")
async def get_me(user: User = Depends(get_current_user)) -> MeResponse:
    return _me_response(user)


@router.put("/me")
async def update_me(
    body: MeUpdateRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> MeResponse:
    db: AsyncSession = request.state.db
    values: dict[str, Any] = {}
    if body.name is not None:
        values["name"] = body.name.strip()
    if body.preferences is not None:
        values["preferences"] = {**(user.preferences or {}), **body.preferences}
    if values:
        await db.execute(update(User).where(User.id == user.id).values(**values))
        await db.commit()
        await db.refresh(user)
    return _me_response(user)


# ---------------------------------------------------------------------------
# Notifications (derived from source health + audit log)
# ---------------------------------------------------------------------------

DEFAULT_NOTIFICATION_PREFS: dict[str, bool] = {
    "sync_failures": True,
    "stale_sources": True,
    "new_sources": False,
    "rate_limits": True,
    "weekly_report": True,
}

STALE_AFTER_HOURS = 24


def _notification_prefs(user: User) -> dict[str, bool]:
    prefs = (user.preferences or {}).get("notifications") or {}
    return {**DEFAULT_NOTIFICATION_PREFS, **{k: bool(v) for k, v in prefs.items()}}


@router.get("/notifications")
async def list_notifications(
    request: Request,
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    from datetime import datetime, timedelta, timezone

    db: AsyncSession = request.state.db
    prefs = _notification_prefs(user)
    now = datetime.now(timezone.utc)
    read_at_raw = (user.preferences or {}).get("notifications_read_at")
    read_at = datetime.fromisoformat(read_at_raw) if read_at_raw else None

    items: list[dict[str, Any]] = []

    sources = (await db.execute(select(DataSource))).scalars().all()
    for s in sources:
        ts = s.last_sync_at or now
        if s.sync_status == SyncStatus.error and prefs["sync_failures"]:
            items.append({
                "id": f"sync-error-{s.id}",
                "kind": "error",
                "title": f"Sync failed: {s.name}",
                "description": (s.last_error or "The last sync attempt returned an error.")[:160],
                "created_at": ts,
                "href": "/sources",
            })
        elif (
            prefs["stale_sources"]
            and s.sync_schedule
            and s.last_sync_at
            and now - s.last_sync_at > timedelta(hours=STALE_AFTER_HOURS)
        ):
            items.append({
                "id": f"stale-{s.id}",
                "kind": "warning",
                "title": f"{s.name} hasn't synced recently",
                "description": f"Last successful sync was {int((now - s.last_sync_at).total_seconds() // 3600)}h ago.",
                "created_at": ts,
                "href": "/sources",
            })
        elif s.last_sync_at and now - s.last_sync_at < timedelta(days=7) and s.sync_status == SyncStatus.idle:
            items.append({
                "id": f"sync-ok-{s.id}-{int(s.last_sync_at.timestamp())}",
                "kind": "success",
                "title": f"Sync completed: {s.name}",
                "description": f"{s.name} is up to date.",
                "created_at": s.last_sync_at,
                "href": "/sources",
            })
    audit_rows = (
        await db.execute(
            select(AuditLog)
            .where(AuditLog.user_id == user.id, AuditLog.action != "query")
            .order_by(AuditLog.created_at.desc())
            .limit(10)
        )
    ).scalars().all()
    for a in audit_rows:
        if a.action == "create_source" and not prefs["new_sources"]:
            continue
        items.append({
            "id": f"audit-{a.id}",
            "kind": "info",
            "title": a.action.replace("_", " ").capitalize(),
            "description": (a.details or {}).get("name") or a.resource,
            "created_at": a.created_at or now,
            "href": "/sources" if a.action == "create_source" else "/profile?tab=activity",
        })

    items.sort(key=lambda x: x["created_at"], reverse=True)
    items = items[:20]
    for it in items:
        created = it["created_at"]
        it["read"] = bool(read_at and created <= read_at)
        it["created_at"] = created.isoformat()

    return {"items": items, "unread": sum(1 for it in items if not it["read"])}


@router.post("/notifications/read", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def mark_notifications_read(
    request: Request,
    user: User = Depends(get_current_user),
) -> None:
    from datetime import datetime, timezone

    db: AsyncSession = request.state.db
    prefs = {**(user.preferences or {}), "notifications_read_at": datetime.now(timezone.utc).isoformat()}
    await db.execute(update(User).where(User.id == user.id).values(preferences=prefs))
    await db.commit()


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_conversation(
    conversation_id: UUID,
    request: Request,
    user: User = Depends(get_current_user),
) -> None:
    db: AsyncSession = request.state.db
    result = await db.execute(
        select(Conversation).where(Conversation.id == conversation_id, Conversation.user_id == user.id)
    )
    conv = result.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    await db.execute(delete(ConversationMessage).where(ConversationMessage.conversation_id == conv.id))
    await db.delete(conv)
    await db.commit()


# ---------------------------------------------------------------------------
# Data Sources
# ---------------------------------------------------------------------------

@router.get("/sources")
async def list_sources(
    request: Request,
    user: User = Depends(get_current_user),
) -> list[SourceResponse]:
    db: AsyncSession = request.state.db
    result = await db.execute(select(DataSource))
    sources = result.scalars().all()
    responses = []
    for s in sources:
        doc_count = await _document_count(db, s.id)
        pids = await _source_project_ids(db, s.id)
        responses.append(SourceResponse(
            id=str(s.id),
            name=s.name,
            type=s.type.value,
            config=s.config or {},
            sync_status=s.sync_status.value,
            sync_schedule=s.sync_schedule,
            last_sync_at=s.last_sync_at.isoformat() if s.last_sync_at else None,
            last_error=s.last_error,
            document_count=doc_count,
            project_ids=pids,
        ))
    return responses


@router.post("/sources", status_code=status.HTTP_201_CREATED)
async def create_source(
    body: SourceCreateRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> SourceResponse:
    db: AsyncSession = request.state.db
    source = DataSource(
        name=body.name,
        type=body.type,
        config=body.config,
        sync_schedule=body.sync_schedule,
    )
    db.add(source)
    await db.flush()
    await _record_audit(db, user.id, "create_source", f"sources/{source.id}", {"name": source.name, "type": source.type.value})
    await db.commit()
    await db.refresh(source)
    return SourceResponse(
        id=str(source.id),
        name=source.name,
        type=source.type.value,
        config=source.config or {},
        sync_status=source.sync_status.value,
        sync_schedule=source.sync_schedule,
        last_sync_at=None,
        last_error=None,
        document_count=0,
        project_ids=[],
    )


@router.put("/sources/{source_id}")
async def update_source(
    source_id: UUID,
    body: SourceUpdateRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> SourceResponse:
    db: AsyncSession = request.state.db
    result = await db.execute(select(DataSource).where(DataSource.id == source_id))
    source = result.scalar_one_or_none()
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")

    if body.name is not None:
        source.name = body.name
    if body.config is not None:
        source.config = body.config
    if body.sync_schedule is not None:
        source.sync_schedule = body.sync_schedule

    await db.commit()
    await db.refresh(source)
    doc_count = await _document_count(db, source.id)
    pids = await _source_project_ids(db, source.id)
    return SourceResponse(
        id=str(source.id),
        name=source.name,
        type=source.type.value,
        config=source.config or {},
        sync_status=source.sync_status.value,
        sync_schedule=source.sync_schedule,
        last_sync_at=source.last_sync_at.isoformat() if source.last_sync_at else None,
        last_error=source.last_error,
        document_count=doc_count,
        project_ids=pids,
    )


@router.post("/sources/{source_id}/sync")
async def sync_source(
    source_id: UUID,
    request: Request,
    user: User = Depends(get_current_user),
) -> dict[str, str]:
    db: AsyncSession = request.state.db
    result = await db.execute(select(DataSource).where(DataSource.id == source_id))
    source = result.scalar_one_or_none()
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")
    if source.sync_status == SyncStatus.running:
        raise HTTPException(status_code=409, detail="Sync already in progress")

    scheduler: "SyncScheduler" = request.app.state.scheduler
    import asyncio
    asyncio.create_task(scheduler._sync_source(source.id, source.type.value))
    return {"status": "started"}


class TestConnectionRequest(BaseModel):
    type: str
    config: dict[str, Any] = Field(default_factory=dict)


@router.post("/sources/test-connection")
async def test_source_connection(
    body: TestConnectionRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Test a source connection before saving."""
    import httpx as _httpx

    source_type = body.type
    config = body.config

    if source_type == "slack":
        bot_token = config.get("bot_token", "") or config.get("user_token", "")
        channels = config.get("channels", [])
        if not bot_token:
            return {"ok": False, "error": "A Slack token is required (bot or user)"}

        async with _httpx.AsyncClient(timeout=10.0) as client:
            # Test auth
            auth_resp = await client.get(
                "https://slack.com/api/auth.test",
                headers={"Authorization": f"Bearer {bot_token}"},
            )
            auth_data = auth_resp.json()
            if not auth_data.get("ok"):
                return {"ok": False, "error": f"Auth failed: {auth_data.get('error', 'unknown')}"}

            team_name = auth_data.get("team", "")
            bot_user = auth_data.get("user", "")

            # Test channel access if channels provided
            channel_results = []
            for ch_id in channels[:5]:
                ch_id = ch_id.strip()
                if not ch_id:
                    continue
                hist_resp = await client.get(
                    "https://slack.com/api/conversations.history",
                    headers={"Authorization": f"Bearer {bot_token}"},
                    params={"channel": ch_id, "limit": 1},
                )
                hist_data = hist_resp.json()
                if hist_data.get("ok"):
                    msg_count = len(hist_data.get("messages", []))
                    channel_results.append({"channel": ch_id, "ok": True, "has_messages": msg_count > 0})
                else:
                    channel_results.append({"channel": ch_id, "ok": False, "error": hist_data.get("error", "unknown")})

            all_channels_ok = all(c["ok"] for c in channel_results) if channel_results else True
            return {
                "ok": all_channels_ok,
                "team": team_name,
                "bot_user": bot_user,
                "channels": channel_results,
                "error": None if all_channels_ok else "Some channels failed — check scopes and bot membership",
            }

    elif source_type == "code":
        repos = config.get("repos", [])
        token = config.get("token", "")
        if not repos:
            return {"ok": False, "error": "At least one repository is required"}

        async with _httpx.AsyncClient(timeout=10.0) as client:
            headers = {"Accept": "application/vnd.github.v3+json"}
            if token:
                headers["Authorization"] = f"token {token}"

            repo_results = []
            for repo in repos[:5]:
                resp = await client.get(f"https://api.github.com/repos/{repo}", headers=headers)
                if resp.status_code == 200:
                    repo_results.append({"repo": repo, "ok": True})
                else:
                    repo_results.append({"repo": repo, "ok": False, "error": f"HTTP {resp.status_code}"})

            all_ok = all(r["ok"] for r in repo_results)
            return {"ok": all_ok, "repos": repo_results, "error": None if all_ok else "Some repos are not accessible"}

    elif source_type == "custom":
        urls = config.get("urls", [])
        if not urls:
            return {"ok": True, "message": "No URLs to test (file-only source)"}

        from app.connectors.web_pipeline import detect_strategy

        async with _httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            url_results = []
            for url in urls[:5]:
                try:
                    resp = await client.head(url)
                    strategy = await detect_strategy(url)
                    url_results.append({
                        "url": url,
                        "ok": resp.status_code < 400,
                        "status": resp.status_code,
                        "strategy": strategy.value,
                    })
                except Exception as exc:
                    url_results.append({"url": url, "ok": False, "error": str(exc)})

            all_ok = all(u["ok"] for u in url_results)
            return {"ok": all_ok, "urls": url_results, "error": None if all_ok else "Some URLs are not reachable"}

    return {"ok": True, "message": f"No test available for source type: {source_type}"}


@router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_source(
    source_id: UUID,
    request: Request,
    user: User = Depends(get_current_user),
) -> None:
    db: AsyncSession = request.state.db
    result = await db.execute(select(DataSource).where(DataSource.id == source_id))
    source = result.scalar_one_or_none()
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")

    await db.execute(delete(ProjectSource).where(ProjectSource.source_id == source_id))
    for EmbTable in (SlackEmbedding, CodeEmbedding, WikiEmbedding, CustomEmbedding):
        await db.execute(delete(EmbTable).where(EmbTable.source_id == source_id))
    await db.delete(source)
    await db.commit()


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------

@router.get("/projects")
async def list_projects(
    request: Request,
    user: User = Depends(get_current_user),
) -> list[ProjectResponse]:
    db: AsyncSession = request.state.db
    result = await db.execute(select(Project))
    projects = result.scalars().all()

    responses = []
    for p in projects:
        member_count = await db.execute(
            select(func.count(ProjectMember.user_id)).where(ProjectMember.project_id == p.id)
        )
        source_count = await db.execute(
            select(func.count(ProjectSource.source_id)).where(ProjectSource.project_id == p.id)
        )
        responses.append(ProjectResponse(
            id=str(p.id),
            name=p.name,
            description=p.description,
            created_at=p.created_at.isoformat(),
            member_count=member_count.scalar() or 0,
            source_count=source_count.scalar() or 0,
        ))
    return responses


@router.post("/projects", status_code=status.HTTP_201_CREATED)
async def create_project(
    body: ProjectCreateRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> ProjectResponse:
    db: AsyncSession = request.state.db
    project = Project(
        name=body.name,
        description=body.description,
        created_by=user.id,
    )
    db.add(project)
    await db.commit()
    await db.refresh(project)

    member = ProjectMember(user_id=user.id, project_id=project.id)
    db.add(member)
    await db.commit()

    return ProjectResponse(
        id=str(project.id),
        name=project.name,
        description=project.description,
        created_at=project.created_at.isoformat(),
        member_count=1,
        source_count=0,
    )


@router.put("/projects/{project_id}")
async def update_project(
    project_id: UUID,
    body: ProjectUpdateRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> ProjectResponse:
    db: AsyncSession = request.state.db
    result = await db.execute(select(Project).where(Project.id == project_id))
    project = result.scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    if body.name is not None:
        project.name = body.name
    if body.description is not None:
        project.description = body.description

    await db.commit()
    await db.refresh(project)

    member_count = await db.execute(
        select(func.count(ProjectMember.user_id)).where(ProjectMember.project_id == project.id)
    )
    source_count = await db.execute(
        select(func.count(ProjectSource.source_id)).where(ProjectSource.project_id == project.id)
    )

    return ProjectResponse(
        id=str(project.id),
        name=project.name,
        description=project.description,
        created_at=project.created_at.isoformat(),
        member_count=member_count.scalar() or 0,
        source_count=source_count.scalar() or 0,
    )


class ProjectSourceRequest(BaseModel):
    source_ids: list[str]


@router.get("/projects/{project_id}/sources")
async def list_project_sources(
    project_id: UUID,
    request: Request,
    user: User = Depends(get_current_user),
) -> list[SourceResponse]:
    db: AsyncSession = request.state.db
    result = await db.execute(
        select(DataSource)
        .join(ProjectSource, ProjectSource.source_id == DataSource.id)
        .where(ProjectSource.project_id == project_id)
    )
    sources = result.scalars().all()
    responses = []
    for s in sources:
        doc_count = await _document_count(db, s.id)
        pids = await _source_project_ids(db, s.id)
        responses.append(SourceResponse(
            id=str(s.id),
            name=s.name,
            type=s.type.value,
            config=s.config or {},
            sync_status=s.sync_status.value,
            sync_schedule=s.sync_schedule,
            last_sync_at=s.last_sync_at.isoformat() if s.last_sync_at else None,
            last_error=s.last_error,
            document_count=doc_count,
            project_ids=pids,
        ))
    return responses


@router.put("/projects/{project_id}/sources")
async def set_project_sources(
    project_id: UUID,
    body: ProjectSourceRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    db: AsyncSession = request.state.db
    project = await db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    await db.execute(
        delete(ProjectSource).where(ProjectSource.project_id == project_id)
    )

    for sid in body.source_ids:
        db.add(ProjectSource(project_id=project_id, source_id=UUID(sid)))

    await db.commit()
    await answer_cache.bump_project_generation([str(project_id)])
    return {"status": "ok", "source_count": len(body.source_ids)}


@router.post("/projects/{project_id}/sources/{source_id}")
async def add_source_to_project(
    project_id: UUID,
    source_id: UUID,
    request: Request,
    user: User = Depends(get_current_user),
) -> dict[str, str]:
    db: AsyncSession = request.state.db
    existing = await db.execute(
        select(ProjectSource).where(
            ProjectSource.project_id == project_id,
            ProjectSource.source_id == source_id,
        )
    )
    if existing.scalar_one_or_none():
        return {"status": "already_linked"}

    db.add(ProjectSource(project_id=project_id, source_id=source_id))
    await db.commit()
    await answer_cache.bump_project_generation([str(project_id)])
    return {"status": "linked"}


@router.delete("/projects/{project_id}/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def remove_source_from_project(
    project_id: UUID,
    source_id: UUID,
    request: Request,
    user: User = Depends(get_current_user),
) -> None:
    db: AsyncSession = request.state.db
    await db.execute(
        delete(ProjectSource).where(
            ProjectSource.project_id == project_id,
            ProjectSource.source_id == source_id,
        )
    )
    await db.commit()
    await answer_cache.bump_project_generation([str(project_id)])


@router.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_project(
    project_id: UUID,
    request: Request,
    user: User = Depends(get_current_user),
) -> None:
    db: AsyncSession = request.state.db
    result = await db.execute(select(Project).where(Project.id == project_id))
    project = result.scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    await db.execute(delete(ProjectMember).where(ProjectMember.project_id == project_id))
    await db.execute(delete(ProjectSource).where(ProjectSource.project_id == project_id))
    await db.delete(project)
    await db.commit()


# ---------------------------------------------------------------------------
# Audit Log & Recent Queries
# ---------------------------------------------------------------------------

class AuditLogResponse(BaseModel):
    id: str
    action: str
    resource: str
    details: dict[str, Any]
    created_at: str

    model_config = {"from_attributes": True}


@router.get("/queries/recent")
async def recent_queries(
    request: Request,
    user: User = Depends(get_current_user),
    limit: int = 10,
) -> list[AuditLogResponse]:
    db: AsyncSession = request.state.db
    result = await db.execute(
        select(AuditLog)
        .where(AuditLog.action == "query")
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    )
    rows = result.scalars().all()
    return [
        AuditLogResponse(
            id=str(r.id),
            action=r.action,
            resource=r.resource,
            details=r.details or {},
            created_at=r.created_at.isoformat(),
        )
        for r in rows
    ]


@router.get("/audit-log")
async def list_audit_log(
    request: Request,
    user: User = Depends(get_current_user),
    limit: int = 50,
    offset: int = 0,
) -> list[AuditLogResponse]:
    db: AsyncSession = request.state.db
    result = await db.execute(
        select(AuditLog)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = result.scalars().all()
    return [
        AuditLogResponse(
            id=str(r.id),
            action=r.action,
            resource=r.resource,
            details=r.details or {},
            created_at=r.created_at.isoformat(),
        )
        for r in rows
    ]


async def _record_audit(
    db: AsyncSession,
    user_id: UUID,
    action: str,
    resource: str,
    details: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> None:
    """Insert an audit log entry."""
    entry = AuditLog(
        user_id=user_id,
        action=action,
        resource=resource,
        details=details or {},
        ip_address=ip_address,
    )
    db.add(entry)
    await db.flush()


# ---------------------------------------------------------------------------
# API Keys
# ---------------------------------------------------------------------------

class ApiKeyResponse(BaseModel):
    id: str
    name: str
    key_prefix: str
    created_at: str
    last_used_at: str | None

    model_config = {"from_attributes": True}


class ApiKeyCreateRequest(BaseModel):
    name: str
    project_id: str | None = None


class ApiKeyCreateResponse(BaseModel):
    id: str
    name: str
    key: str
    key_prefix: str
    created_at: str


@router.get("/keys")
async def list_api_keys(
    request: Request,
    user: User = Depends(get_current_user),
) -> list[ApiKeyResponse]:
    db: AsyncSession = request.state.db
    result = await db.execute(
        select(ApiKey).where(ApiKey.user_id == user.id).order_by(ApiKey.created_at.desc())
    )
    keys = result.scalars().all()
    return [
        ApiKeyResponse(
            id=str(k.id),
            name=k.name,
            key_prefix=k.key_prefix,
            created_at=k.created_at.isoformat(),
            last_used_at=k.last_used_at.isoformat() if k.last_used_at else None,
        )
        for k in keys
    ]


@router.post("/keys", status_code=status.HTTP_201_CREATED)
async def create_api_key(
    body: ApiKeyCreateRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> ApiKeyCreateResponse:
    import secrets

    db: AsyncSession = request.state.db
    auth_cfg = request.app.state.settings.auth
    if not auth_cfg.allow_api_keys:
        raise HTTPException(status_code=403, detail="API key authentication is disabled by an administrator")
    if auth_cfg.require_project_scope and not getattr(body, "project_id", None):
        raise HTTPException(status_code=400, detail="API keys must be scoped to a project")
    raw_key = f"dk_{secrets.token_urlsafe(32)}"
    key_hash = _hash_key(raw_key)
    prefix = raw_key[:8] + "..."

    api_key = ApiKey(
        user_id=user.id,
        name=body.name,
        key_hash=key_hash,
        key_prefix=prefix,
        project_id=UUID(body.project_id) if body.project_id else None,
    )
    db.add(api_key)
    await _record_audit(db, user.id, "create_key", f"api_keys/{api_key.id}", {"name": body.name})
    await db.commit()
    await db.refresh(api_key)

    return ApiKeyCreateResponse(
        id=str(api_key.id),
        name=api_key.name,
        key=raw_key,
        key_prefix=prefix,
        created_at=api_key.created_at.isoformat(),
    )


@router.delete("/keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def revoke_api_key(
    key_id: UUID,
    request: Request,
    user: User = Depends(get_current_user),
) -> None:
    db: AsyncSession = request.state.db
    result = await db.execute(
        select(ApiKey).where(ApiKey.id == key_id, ApiKey.user_id == user.id)
    )
    api_key = result.scalar_one_or_none()
    if api_key is None:
        raise HTTPException(status_code=404, detail="API key not found")

    await _record_audit(db, user.id, "revoke_key", f"api_keys/{key_id}", {"name": api_key.name})
    await db.delete(api_key)
    await db.commit()


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

class SettingsResponse(BaseModel):
    general: dict[str, Any]
    llm_providers: dict[str, Any]
    search: dict[str, Any]
    auth: dict[str, Any]
    notifications: dict[str, Any]


ALL_RETRIEVERS = ["vector", "fulltext", "code", "thread_summary", "slack_fts", "wiki_vector"]


def _redact(value: str) -> str:
    """Redact a sensitive value."""
    if not value:
        return ""
    return value[:4] + "****" if len(value) > 4 else "****"


@router.get("/settings")
async def get_settings(
    request: Request,
    user: User = Depends(get_current_user),
) -> SettingsResponse:
    settings = request.app.state.settings

    def _cap(pmc) -> dict[str, Any]:
        return {
            "provider": pmc.provider,
            "model": pmc.model,
            "api_key": _redact(pmc.api_key),
            "has_key": bool(pmc.api_key),
            "base_url": pmc.base_url or "",
        }

    from app.providers.registry import AVAILABLE_PROVIDERS

    auth = settings.auth
    weights = {name: float(settings.search.retriever_weights.get(name, 1.0)) for name in ALL_RETRIEVERS}

    return SettingsResponse(
        general={
            "instance_name": settings.app.name,
            "instance_url": settings.app.url,
            "default_project_id": settings.app.default_project_id,
            "query_log_retention_days": settings.app.query_log_retention_days,
            "audit_log_retention_days": settings.app.audit_log_retention_days,
            "host": settings.server.host,
            "port": settings.server.port,
            "log_level": settings.server.log_level,
            "cors_origins": settings.server.cors_origins,
        },
        llm_providers={
            "available_providers": AVAILABLE_PROVIDERS,
            "embed": _cap(settings.providers.embed),
            "distill": _cap(settings.providers.distill),
            "rerank": _cap(settings.providers.rerank),
            "synthesize": _cap(settings.providers.synthesize),
        },
        search={
            "rrf_k": settings.search.rrf_k,
            "rerank_top_n": settings.search.rerank_top_n,
            "rerank_enabled": settings.search.rerank_enabled,
            "rerank_timeout_s": settings.search.rerank_timeout_s,
            "max_results_per_source": settings.search.max_results_per_source,
            "context_expansion_chunks": settings.search.context_expansion_chunks,
            "context_expansion_top_n": settings.search.context_expansion_top_n,
            "synthesis_max_chars_per_item": settings.search.synthesis_max_chars_per_item,
            "synthesis_max_total_chars": settings.search.synthesis_max_total_chars,
            "retriever_weights": weights,
            "age_decay": settings.search.age_decay.model_dump(),
            "answer_cache": settings.search.answer_cache.model_dump(),
        },
        auth={
            "mode": "oidc" if auth.oidc_issuer else "api_key",
            "oidc_provider": auth.oidc_provider,
            "oidc_issuer": auth.oidc_issuer,
            "oidc_audience": auth.oidc_audience,
            "oidc_jwks_url": auth.oidc_jwks_url,
            "oidc_client_id": auth.oidc_client_id,
            "has_client_secret": bool(auth.oidc_client_secret),
            "default_role": auth.default_role,
            "allow_api_keys": auth.allow_api_keys,
            "require_project_scope": auth.require_project_scope,
            "invite_expiry_days": auth.invite_expiry_days,
            "invite_allowed_domains": auth.invite_allowed_domains,
        },
        notifications={
            "prefs": _notification_prefs(user),
            "note": "Notification preferences are saved per user.",
        },
    )


class SettingsUpdateRequest(BaseModel):
    app: dict[str, Any] | None = None
    providers: dict[str, Any] | None = None
    search: dict[str, Any] | None = None
    server: dict[str, Any] | None = None
    auth: dict[str, Any] | None = None
    notifications: dict[str, bool] | None = None


def _is_secret_placeholder(val: Any) -> bool:
    return not isinstance(val, str) or val == "" or "****" in val


@router.put("/settings")
async def update_settings(
    body: SettingsUpdateRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> SettingsResponse:
    """Persist settings to config.yaml (instance-wide) and the user row (notifications), then hot-reload."""
    import os
    from app.config import load_settings
    from app.providers.registry import ProviderRegistry

    role = user.role.value if hasattr(user.role, "value") else str(user.role)
    touches_config = any([body.app, body.providers, body.search, body.server, body.auth])
    if touches_config and role != "admin":
        raise HTTPException(status_code=403, detail="Only admins can change instance settings")

    if body.notifications is not None:
        db: AsyncSession = request.state.db
        prefs = {**(user.preferences or {}), "notifications": {k: bool(v) for k, v in body.notifications.items()}}
        await db.execute(update(User).where(User.id == user.id).values(preferences=prefs))
        await db.commit()
        await db.refresh(user)

    if not touches_config:
        return await get_settings(request, user)

    config_path = Path(os.environ.get("DK_CONFIG_PATH", "../config.yaml")).resolve()
    if not config_path.exists():
        raise HTTPException(status_code=500, detail="Config file not found")

    with open(config_path) as f:
        raw = yaml.safe_load(f) or {}

    if body.app:
        existing_app = raw.get("app", {}) or {}
        for key in ("name", "url", "default_project_id"):
            if key in body.app:
                existing_app[key] = str(body.app[key] or "")
        for key in ("query_log_retention_days", "audit_log_retention_days"):
            if key in body.app:
                existing_app[key] = max(1, int(body.app[key]))
        raw["app"] = existing_app

    if body.providers:
        existing = raw.get("providers", {}) or {}
        for cap in ("embed", "distill", "rerank", "synthesize"):
            if cap in body.providers:
                cap_update = body.providers[cap] or {}
                existing.setdefault(cap, {})
                for field in ("provider", "model", "api_key", "base_url"):
                    if field in cap_update:
                        val = cap_update[field]
                        if field == "api_key" and _is_secret_placeholder(val):
                            continue
                        existing[cap][field] = val
        raw["providers"] = existing

    if body.search:
        existing_search = raw.get("search", {}) or {}
        for key in (
            "rrf_k", "rerank_top_n", "max_results_per_source", "context_expansion_chunks",
            "context_expansion_top_n", "synthesis_max_chars_per_item", "synthesis_max_total_chars",
        ):
            if key in body.search:
                existing_search[key] = int(body.search[key])
        if "rerank_enabled" in body.search:
            existing_search["rerank_enabled"] = bool(body.search["rerank_enabled"])
        if "rerank_timeout_s" in body.search:
            existing_search["rerank_timeout_s"] = max(0.5, float(body.search["rerank_timeout_s"]))
        if "retriever_weights" in body.search:
            existing_search["retriever_weights"] = {
                k: float(v) for k, v in (body.search["retriever_weights"] or {}).items() if k in ALL_RETRIEVERS
            }
        if "age_decay" in body.search:
            existing_decay = existing_search.get("age_decay", {}) or {}
            existing_decay.update({k: int(v) for k, v in (body.search["age_decay"] or {}).items()})
            existing_search["age_decay"] = existing_decay
        if "answer_cache" in body.search:
            ac_in = body.search["answer_cache"] or {}
            ac = existing_search.get("answer_cache", {}) or {}
            if "enabled" in ac_in:
                ac["enabled"] = bool(ac_in["enabled"])
            if "project_ids" in ac_in:
                ac["project_ids"] = [str(p) for p in (ac_in["project_ids"] or [])]
            if "similarity_threshold" in ac_in:
                ac["similarity_threshold"] = min(1.0, max(0.5, float(ac_in["similarity_threshold"])))
            if "ttl_seconds" in ac_in:
                ac["ttl_seconds"] = max(60, int(ac_in["ttl_seconds"]))
            if "max_entries_per_scope" in ac_in:
                ac["max_entries_per_scope"] = max(1, int(ac_in["max_entries_per_scope"]))
            existing_search["answer_cache"] = ac
        raw["search"] = existing_search

    if body.server:
        existing_server = raw.get("server", {}) or {}
        for key in ("host", "log_level"):
            if key in body.server and body.server[key]:
                existing_server[key] = str(body.server[key])
        if "port" in body.server:
            existing_server["port"] = int(body.server["port"])
        if "cors_origins" in body.server:
            origins = body.server["cors_origins"]
            if isinstance(origins, str):
                origins = [o.strip() for o in origins.replace("\n", ",").split(",") if o.strip()]
            existing_server["cors_origins"] = list(origins)
        raw["server"] = existing_server

    if body.auth:
        existing_auth = raw.get("auth", {}) or {}
        oidc = existing_auth.get("oidc", {}) or {}
        if "oidc_provider" in body.auth:
            oidc["provider"] = str(body.auth["oidc_provider"] or "")
        if "oidc_client_id" in body.auth:
            oidc["client_id"] = str(body.auth["oidc_client_id"] or "")
        if "oidc_client_secret" in body.auth and not _is_secret_placeholder(body.auth["oidc_client_secret"]):
            oidc["client_secret"] = str(body.auth["oidc_client_secret"])
        existing_auth["oidc"] = oidc
        for key in ("oidc_issuer", "oidc_audience", "oidc_jwks_url", "default_role"):
            if key in body.auth:
                existing_auth[key] = str(body.auth[key] or "")
        for key in ("allow_api_keys", "require_project_scope"):
            if key in body.auth:
                existing_auth[key] = bool(body.auth[key])
        if "invite_expiry_days" in body.auth:
            try:
                existing_auth["invite_expiry_days"] = max(1, min(365, int(body.auth["invite_expiry_days"])))
            except (TypeError, ValueError):
                pass
        if "invite_allowed_domains" in body.auth:
            domains_raw = body.auth["invite_allowed_domains"]
            if isinstance(domains_raw, str):
                domains_raw = [domains_raw]
            existing_auth["invite_allowed_domains"] = [
                d.strip().lower().lstrip("@")
                for d in (domains_raw or [])
                if isinstance(d, str) and d.strip()
            ]
        raw["auth"] = existing_auth

    with open(config_path, "w") as f:
        yaml.dump(raw, f, default_flow_style=False, sort_keys=False)

    new_settings = load_settings()
    request.app.state.settings = new_settings

    if body.providers or body.search:
        new_registry = ProviderRegistry(new_settings.providers)
        old_registry = request.app.state.provider_registry
        request.app.state.provider_registry = new_registry
        session_factory = request.app.state.session_factory
        request.app.state.search_pipeline_factory = lambda db: __import__(
            "app.search.pipeline", fromlist=["SearchPipeline"]
        ).SearchPipeline(db, new_registry, new_settings.search, session_factory=session_factory)
        await old_registry.close()

    await _record_audit(
        request.state.db, user.id, "update_settings", "settings",
        {"sections": [k for k in ("app", "providers", "search", "server", "auth") if getattr(body, k)]},
    )
    await request.state.db.commit()

    return await get_settings(request, user)


class ProviderTestRequest(BaseModel):
    capability: str = Field(pattern="^(embed|distill|rerank|synthesize)$")
    provider: str
    model: str
    api_key: str = ""
    base_url: str = ""


@router.post("/settings/test-provider")
async def test_provider(
    body: ProviderTestRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Make a tiny real call against a provider/model to verify the configuration."""
    import asyncio
    import time

    from app.providers.registry import _PROVIDER_CLASSES

    cls = _PROVIDER_CLASSES.get(body.provider)
    if cls is None:
        return {"ok": False, "error": f"Unknown provider '{body.provider}'"}

    settings = request.app.state.settings
    api_key = body.api_key
    if _is_secret_placeholder(api_key):
        configured = getattr(settings.providers, body.capability)
        api_key = configured.api_key if configured.provider == body.provider else ""
        if not api_key:
            for cap in ("embed", "distill", "rerank", "synthesize"):
                pmc = getattr(settings.providers, cap)
                if pmc.provider == body.provider and pmc.api_key:
                    api_key = pmc.api_key
                    break

    provider = cls(model=body.model, api_key=api_key, base_url=body.base_url or "")
    started = time.perf_counter()
    try:
        if body.capability == "embed":
            vectors = await asyncio.wait_for(provider.embed(["connection test"]), timeout=25)
            dims = len(vectors[0]) if vectors and vectors[0] else 0
            if dims == 0 or all(v == 0 for v in vectors[0]):
                return {"ok": False, "error": "Provider returned an empty embedding — it may not support embeddings"}
            detail = f"{dims}-dimensional embedding"
        else:
            async def _collect() -> str:
                parts: list[str] = []
                async for chunk in provider.complete(
                    [{"role": "user", "content": "Reply with the single word OK."}], max_tokens=8,
                ):
                    parts.append(chunk)
                    if len("".join(parts)) > 40:
                        break
                return "".join(parts).strip()

            text_out = await asyncio.wait_for(_collect(), timeout=30)
            if not text_out:
                return {"ok": False, "error": "Provider returned an empty completion"}
            detail = f'Model replied "{text_out[:40]}"'
        latency_ms = int((time.perf_counter() - started) * 1000)
        return {"ok": True, "latency_ms": latency_ms, "detail": detail}
    except asyncio.TimeoutError:
        return {"ok": False, "error": "Timed out waiting for the provider"}
    except Exception as exc:
        msg = str(exc).splitlines()[0] if str(exc) else exc.__class__.__name__
        if "401" in msg or "403" in msg:
            msg = "Authentication failed — check the API key"
        elif "404" in msg:
            msg = f"Model or endpoint not found ({body.model})"
        elif "Connect" in msg or "connection" in msg.lower():
            msg = f"Could not connect to {body.base_url or 'the provider endpoint'}"
        return {"ok": False, "error": msg[:200]}
    finally:
        close = getattr(provider, "close", None)
        if close:
            try:
                await close()
            except Exception:
                pass


class ProviderModelsRequest(BaseModel):
    provider: str
    api_key: str = ""
    base_url: str = ""


@router.post("/settings/provider-models")
async def list_provider_models(
    body: ProviderModelsRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Fetch the live list of models a provider exposes, so they can be picked from a list.

    Reuses the stored credential when the submitted key is a redacted placeholder.
    """
    from app.providers.registry import _PROVIDER_CLASSES

    cls = _PROVIDER_CLASSES.get(body.provider)
    if cls is None:
        return {"ok": False, "models": [], "error": f"Unknown provider '{body.provider}'"}

    settings = request.app.state.settings
    api_key = body.api_key
    if _is_secret_placeholder(api_key):
        api_key = ""
        for cap in ("embed", "distill", "rerank", "synthesize"):
            pmc = getattr(settings.providers, cap)
            if pmc.provider == body.provider and pmc.api_key:
                api_key = pmc.api_key
                break

    provider = cls(model="", api_key=api_key, base_url=body.base_url or "")
    lister = getattr(provider, "list_models", None)
    if lister is None:
        return {"ok": False, "models": [], "error": f"'{body.provider}' does not support listing models"}
    try:
        import asyncio

        models = await asyncio.wait_for(lister(), timeout=20)
        return {"ok": True, "models": models}
    except asyncio.TimeoutError:
        return {"ok": False, "models": [], "error": "Timed out fetching models from the provider"}
    except Exception as exc:
        msg = str(exc).splitlines()[0] if str(exc) else exc.__class__.__name__
        if "401" in msg or "403" in msg:
            msg = "Authentication failed — check the API key"
        elif "Connect" in msg or "connection" in msg.lower():
            msg = f"Could not connect to {body.base_url or 'the provider endpoint'}"
        return {"ok": False, "models": [], "error": msg[:200]}
    finally:
        close = getattr(provider, "close", None)
        if close:
            try:
                await close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# User management (admin)
# ---------------------------------------------------------------------------

class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    role: str
    created_at: str
    api_key_count: int
    last_active_at: str | None


class UserCreateRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    name: str = Field(min_length=1, max_length=256)
    role: str = Field(default="member", pattern="^(admin|member|viewer)$")


class UserUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=256)
    role: str | None = Field(default=None, pattern="^(admin|member|viewer)$")


async def _count_admins(db: AsyncSession) -> int:
    result = await db.execute(select(func.count()).select_from(User).where(User.role == UserRole.admin))
    return int(result.scalar_one())


@router.get("/users")
async def list_users(
    request: Request,
    admin: User = Depends(require_role("admin")),
) -> list[UserResponse]:
    db: AsyncSession = request.state.db
    key_count = func.count(ApiKey.id)
    last_used = func.max(ApiKey.last_used_at)
    result = await db.execute(
        select(User, key_count, last_used)
        .outerjoin(ApiKey, ApiKey.user_id == User.id)
        .group_by(User.id)
        .order_by(User.created_at.asc())
    )
    rows = result.all()
    return [
        UserResponse(
            id=str(u.id),
            email=u.email,
            name=u.name,
            role=u.role.value if hasattr(u.role, "value") else str(u.role),
            created_at=u.created_at.isoformat() if u.created_at else "",
            api_key_count=int(cnt or 0),
            last_active_at=last.isoformat() if last else None,
        )
        for (u, cnt, last) in rows
    ]


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user(
    body: UserCreateRequest,
    request: Request,
    admin: User = Depends(require_role("admin")),
) -> UserResponse:
    db: AsyncSession = request.state.db
    email = body.email.strip().lower()
    existing = await db.execute(select(User).where(func.lower(User.email) == email))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="A user with that email already exists")

    new_user = User(email=email, name=body.name.strip(), role=UserRole(body.role))
    db.add(new_user)
    await _record_audit(db, admin.id, "create_user", f"users/{new_user.id}", {"email": email, "role": body.role})
    await db.commit()
    await db.refresh(new_user)
    return UserResponse(
        id=str(new_user.id),
        email=new_user.email,
        name=new_user.name,
        role=new_user.role.value,
        created_at=new_user.created_at.isoformat() if new_user.created_at else "",
        api_key_count=0,
        last_active_at=None,
    )


@router.patch("/users/{user_id}")
async def update_user(
    user_id: UUID,
    body: UserUpdateRequest,
    request: Request,
    admin: User = Depends(require_role("admin")),
) -> UserResponse:
    db: AsyncSession = request.state.db
    result = await db.execute(select(User).where(User.id == user_id))
    target = result.scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")

    # Guard: don't let the last admin demote themselves out of the admin role.
    if body.role is not None and target.role == UserRole.admin and body.role != "admin":
        if await _count_admins(db) <= 1:
            raise HTTPException(status_code=400, detail="Cannot remove the last remaining admin")

    values: dict[str, Any] = {}
    if body.name is not None:
        values["name"] = body.name.strip()
    if body.role is not None:
        values["role"] = UserRole(body.role)
    if values:
        await db.execute(update(User).where(User.id == user_id).values(**values))
        await _record_audit(db, admin.id, "update_user", f"users/{user_id}", {k: str(v) for k, v in values.items()})
        await db.commit()
        await db.refresh(target)

    cnt_res = await db.execute(select(func.count(ApiKey.id), func.max(ApiKey.last_used_at)).where(ApiKey.user_id == user_id))
    cnt, last = cnt_res.one()
    return UserResponse(
        id=str(target.id),
        email=target.email,
        name=target.name,
        role=target.role.value if hasattr(target.role, "value") else str(target.role),
        created_at=target.created_at.isoformat() if target.created_at else "",
        api_key_count=int(cnt or 0),
        last_active_at=last.isoformat() if last else None,
    )


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_user(
    user_id: UUID,
    request: Request,
    admin: User = Depends(require_role("admin")),
) -> None:
    db: AsyncSession = request.state.db
    if user_id == admin.id:
        raise HTTPException(status_code=400, detail="You cannot delete your own account")

    result = await db.execute(select(User).where(User.id == user_id))
    target = result.scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")
    if target.role == UserRole.admin and await _count_admins(db) <= 1:
        raise HTTPException(status_code=400, detail="Cannot delete the last remaining admin")

    await db.execute(delete(ApiKey).where(ApiKey.user_id == user_id))
    await db.execute(delete(ProjectMember).where(ProjectMember.user_id == user_id))
    # Clear invitation references so the FKs (invited_by / accepted_user_id) don't block deletion.
    await db.execute(delete(Invitation).where(Invitation.invited_by == user_id))
    await db.execute(
        update(Invitation).where(Invitation.accepted_user_id == user_id).values(accepted_user_id=None)
    )
    await _record_audit(db, admin.id, "delete_user", f"users/{user_id}", {"email": target.email})
    await db.execute(delete(User).where(User.id == user_id))
    await db.commit()


# ---------------------------------------------------------------------------
# Invitations (admin)
# ---------------------------------------------------------------------------

_INVITE_TTL_DAYS = 7


class InviteItem(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    name: str = Field(default="", max_length=256)
    role: str = Field(default="member", pattern="^(admin|member|viewer)$")


class InviteCreateRequest(BaseModel):
    invites: list[InviteItem] = Field(min_length=1, max_length=25)


class InviteResponse(BaseModel):
    id: str
    email: str
    name: str
    role: str
    status: str
    token: str
    invited_by_name: str
    created_at: str
    expires_at: str | None
    accepted_at: str | None


class InviteAcceptRequest(BaseModel):
    token: str = Field(min_length=8, max_length=128)
    name: str = Field(default="", max_length=256)


def _invite_to_response(inv: Invitation, invited_by_name: str) -> InviteResponse:
    return InviteResponse(
        id=str(inv.id),
        email=inv.email,
        name=inv.name or "",
        role=inv.role.value if hasattr(inv.role, "value") else str(inv.role),
        status=inv.status.value if hasattr(inv.status, "value") else str(inv.status),
        token=inv.token,
        invited_by_name=invited_by_name,
        created_at=inv.created_at.isoformat() if inv.created_at else "",
        expires_at=inv.expires_at.isoformat() if inv.expires_at else None,
        accepted_at=inv.accepted_at.isoformat() if inv.accepted_at else None,
    )


@router.get("/invitations")
async def list_invitations(
    request: Request,
    admin: User = Depends(require_role("admin")),
    status_filter: str | None = None,
) -> list[InviteResponse]:
    """List invitations, most recent first. Pass status_filter=pending to narrow."""
    db: AsyncSession = request.state.db
    stmt = (
        select(Invitation, User.name)
        .outerjoin(User, User.id == Invitation.invited_by)
        .order_by(Invitation.created_at.desc())
    )
    if status_filter in {s.value for s in InviteStatus}:
        stmt = stmt.where(Invitation.status == InviteStatus(status_filter))
    result = await db.execute(stmt)
    return [_invite_to_response(inv, by_name or "") for (inv, by_name) in result.all()]


@router.post("/invitations", status_code=status.HTTP_201_CREATED)
async def create_invitations(
    body: InviteCreateRequest,
    request: Request,
    admin: User = Depends(require_role("admin")),
) -> dict[str, Any]:
    """Create one or more invitations. Skips existing users and refreshes duplicate pending invites."""
    import secrets
    from datetime import datetime, timedelta, timezone

    db: AsyncSession = request.state.db
    auth_cfg = request.app.state.settings.auth
    ttl_days = getattr(auth_cfg, "invite_expiry_days", _INVITE_TTL_DAYS) or _INVITE_TTL_DAYS
    allowed_domains = {
        d.strip().lower().lstrip("@")
        for d in getattr(auth_cfg, "invite_allowed_domains", []) or []
        if d.strip()
    }
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=ttl_days)
    created: list[InviteResponse] = []
    errors: list[dict[str, str]] = []
    seen: set[str] = set()

    for item in body.invites:
        email = item.email.strip().lower()
        if not email or "@" not in email:
            errors.append({"email": item.email, "detail": "Invalid email address"})
            continue
        if allowed_domains and email.rsplit("@", 1)[-1] not in allowed_domains:
            errors.append({"email": email, "detail": "Email domain is not on the allowed list"})
            continue
        if email in seen:
            continue
        seen.add(email)

        existing_user = await db.execute(select(User.id).where(func.lower(User.email) == email))
        if existing_user.scalar_one_or_none() is not None:
            errors.append({"email": email, "detail": "Already a member"})
            continue

        token = secrets.token_urlsafe(32)
        # Refresh an outstanding pending invite for the same email instead of duplicating.
        dup = await db.execute(
            select(Invitation).where(
                func.lower(Invitation.email) == email, Invitation.status == InviteStatus.pending
            )
        )
        inv = dup.scalar_one_or_none()
        if inv is not None:
            inv.name = item.name.strip() or inv.name
            inv.role = UserRole(item.role)
            inv.token = token
            inv.invited_by = admin.id
            inv.expires_at = expires
        else:
            inv = Invitation(
                email=email,
                name=item.name.strip(),
                role=UserRole(item.role),
                token=token,
                status=InviteStatus.pending,
                invited_by=admin.id,
                expires_at=expires,
            )
            db.add(inv)
        await db.flush()
        created.append(_invite_to_response(inv, admin.name))

    if created:
        await _record_audit(
            db, admin.id, "create_invitations", "invitations",
            {"emails": [c.email for c in created]},
        )
    await db.commit()
    return {"created": [c.model_dump() for c in created], "errors": errors}


@router.post("/invitations/{invite_id}/resend")
async def resend_invitation(
    invite_id: UUID,
    request: Request,
    admin: User = Depends(require_role("admin")),
) -> InviteResponse:
    """Regenerate the token and extend the expiry of a pending invitation."""
    import secrets
    from datetime import datetime, timedelta, timezone

    db: AsyncSession = request.state.db
    result = await db.execute(select(Invitation).where(Invitation.id == invite_id))
    inv = result.scalar_one_or_none()
    if inv is None:
        raise HTTPException(status_code=404, detail="Invitation not found")
    if inv.status == InviteStatus.accepted:
        raise HTTPException(status_code=400, detail="That invitation was already accepted")
    ttl_days = getattr(request.app.state.settings.auth, "invite_expiry_days", _INVITE_TTL_DAYS) or _INVITE_TTL_DAYS
    inv.token = secrets.token_urlsafe(32)
    inv.status = InviteStatus.pending
    inv.expires_at = datetime.now(timezone.utc) + timedelta(days=ttl_days)
    inv.invited_by = admin.id
    await _record_audit(db, admin.id, "resend_invitation", f"invitations/{invite_id}", {"email": inv.email})
    await db.commit()
    await db.refresh(inv)
    return _invite_to_response(inv, admin.name)


@router.delete("/invitations/{invite_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def revoke_invitation(
    invite_id: UUID,
    request: Request,
    admin: User = Depends(require_role("admin")),
) -> None:
    """Revoke a pending invitation (kept for the audit trail)."""
    db: AsyncSession = request.state.db
    result = await db.execute(select(Invitation).where(Invitation.id == invite_id))
    inv = result.scalar_one_or_none()
    if inv is None:
        raise HTTPException(status_code=404, detail="Invitation not found")
    inv.status = InviteStatus.revoked
    await _record_audit(db, admin.id, "revoke_invitation", f"invitations/{invite_id}", {"email": inv.email})
    await db.commit()


@router.get("/invitations/lookup/{token}")
async def lookup_invitation(token: str, request: Request) -> dict[str, Any]:
    """Public: resolve an invite token so the accept page can show who's invited and to what."""
    from datetime import datetime, timezone

    db: AsyncSession = request.state.db
    result = await db.execute(select(Invitation).where(Invitation.token == token))
    inv = result.scalar_one_or_none()
    if inv is None:
        raise HTTPException(status_code=404, detail="This invitation link is not valid")
    valid = inv.status == InviteStatus.pending and (
        inv.expires_at is None or inv.expires_at > datetime.now(timezone.utc)
    )
    return {
        "email": inv.email,
        "name": inv.name or "",
        "role": inv.role.value if hasattr(inv.role, "value") else str(inv.role),
        "status": inv.status.value if hasattr(inv.status, "value") else str(inv.status),
        "valid": valid,
        "expired": inv.status == InviteStatus.pending and not valid,
    }


@router.post("/invitations/accept")
async def accept_invitation(body: InviteAcceptRequest, request: Request) -> dict[str, Any]:
    """Public: accept an invite, provisioning the user record it was issued for."""
    from datetime import datetime, timezone

    db: AsyncSession = request.state.db
    result = await db.execute(select(Invitation).where(Invitation.token == body.token))
    inv = result.scalar_one_or_none()
    if inv is None:
        raise HTTPException(status_code=404, detail="This invitation link is not valid")
    now = datetime.now(timezone.utc)
    if inv.status != InviteStatus.pending:
        raise HTTPException(status_code=400, detail="This invitation is no longer active")
    if inv.expires_at is not None and inv.expires_at <= now:
        inv.status = InviteStatus.expired
        await db.commit()
        raise HTTPException(status_code=400, detail="This invitation has expired")

    existing = await db.execute(select(User).where(func.lower(User.email) == inv.email))
    user = existing.scalar_one_or_none()
    if user is None:
        user = User(
            email=inv.email,
            name=(body.name.strip() or inv.name or inv.email.split("@")[0]),
            role=inv.role,
        )
        db.add(user)
        await db.flush()
    inv.status = InviteStatus.accepted
    inv.accepted_at = now
    inv.accepted_user_id = user.id
    await db.commit()
    return {"ok": True, "email": inv.email, "name": user.name, "role": user.role.value}


# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------

@router.get("/analytics")
async def get_analytics(
    request: Request,
    user: User = Depends(get_current_user),
    days: int = 30,
) -> dict[str, Any]:
    """Return aggregated analytics for the dashboard."""
    db: AsyncSession = request.state.db

    query_volume = await db.execute(
        text("""
            SELECT DATE(created_at) AS day, COUNT(*) AS count
            FROM audit_log
            WHERE action = 'query'
              AND created_at >= NOW() - make_interval(days => :days_int)
            GROUP BY DATE(created_at)
            ORDER BY day
        """),
        {"days_int": days},
    )
    volume_data = [
        {"date": row.day.isoformat(), "count": row.count}
        for row in query_volume.fetchall()
    ]

    top_queries_result = await db.execute(
        text("""
            SELECT details->>'query' AS query_text, COUNT(*) AS count
            FROM audit_log
            WHERE action = 'query'
              AND created_at >= NOW() - make_interval(days => :days_int)
              AND details->>'query' IS NOT NULL
            GROUP BY details->>'query'
            ORDER BY count DESC
            LIMIT 10
        """),
        {"days_int": days},
    )
    top_queries = [
        {"query": row.query_text, "count": row.count}
        for row in top_queries_result.fetchall()
    ]

    source_usage = []
    for tbl in _EMBEDDING_TABLES:
        result = await db.execute(
            select(
                DataSource.name,
                DataSource.type,
                func.count(tbl.id).label("doc_count"),
            )
            .join(DataSource, DataSource.id == tbl.source_id)
            .group_by(DataSource.name, DataSource.type)
        )
        for row in result.fetchall():
            source_usage.append({
                "source_name": row.name,
                "source_type": row.type.value if hasattr(row.type, "value") else str(row.type),
                "document_count": row.doc_count,
            })

    total_queries_result = await db.execute(
        text("""
            SELECT COUNT(*) FROM audit_log
            WHERE action = 'query'
              AND created_at >= NOW() - make_interval(days => :days_int)
        """),
        {"days_int": days},
    )
    total_queries = total_queries_result.scalar() or 0

    return {
        "period_days": days,
        "total_queries": total_queries,
        "query_volume": volume_data,
        "top_queries": top_queries,
        "source_usage": source_usage,
        # Process-wide counters since this worker started: cache hit/miss per layer
        # (embedding, rerank, answer) and LLM token usage incl. provider-cached reads.
        "cache": answer_cache.stats(),
    }


# ---------------------------------------------------------------------------
# Usage / Rate Limit Stats
# ---------------------------------------------------------------------------

@router.get("/usage")
async def get_user_usage(
    request: Request,
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Return rate limit and token budget stats for the current user."""
    return await get_usage_stats(request, str(user.id))


