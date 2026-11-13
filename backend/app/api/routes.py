"""API route definitions."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel
from uuid import UUID

if TYPE_CHECKING:
    from app.sync.scheduler import SyncScheduler

from fastapi import APIRouter, Depends, HTTPException, Request, status
from datetime import datetime, timezone

from fastapi.responses import Response, StreamingResponse
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from pathlib import Path

from app import ingest_policy
from app.query.orchestrator import HISTORY_TURNS
from app import cache as answer_cache
from app.api.auth import get_current_user, require_account_access, require_role, _hash_key
from app.repositories.api_keys import ApiKeysRepository
from app.repositories.errors import SourceAwaitingApprovalError, SourceGovernanceError
from app.repositories.errors import (
    ApiKeyNotFoundError,
    CredentialReentryRequiredError,
    InvalidInvitationError,
    SourceNotFoundError,
    SyncInProgressError,
)
from app.repositories.invitations import (
    InvitationsRepository,
    InvitePolicy,
    NewInvite,
    invitation_is_valid,
)
from app import notifications as notify
from app.repositories.analytics import AnalyticsRepository
from app.repositories.audit import AuditRepository
from app.repositories.conversations import ConversationsRepository
from app.repositories.projects import ProjectsRepository, ProjectWithCounts
from app.repositories.sources import SourcesRepository, SourceWithDetails
from app.repositories.policy import PolicyRepository
from app.repositories.users import UsersRepository
from app.policy import current_policy
from app.access import read_scope
from app.settings_store import SettingsResponse, SettingsStore, SettingsUpdateRequest
from app.providers.registry import provider_readiness
from app.api.ratelimit import check_rate_limit, check_rate_limit_anon, check_token_budget, track_token_usage, get_usage_stats
from app.api.schemas import (
    ApiKeyCreateRequest,
    ApiKeyCreateResponse,
    ApiKeyResponse,
    AuditLogResponse,
    ConversationDetail,
    ConversationMessageResponse,
    ConversationRenameRequest,
    ConversationSummary,
    DashboardStatsResponse,
    InviteAcceptRequest,
    InviteCreateRequest,
    InviteItem,
    InviteResponse,
    MeResponse,
    MeUpdateRequest,
    ProjectCreateRequest,
    ProjectResponse,
    ProjectSourceRequest,
    ProjectUpdateRequest,
    ProviderModelsRequest,
    ProviderTestRequest,
    QueryFilters,
    QueryRequest,
    SourceCreateRequest,
    SourceResponse,
    SourceUpdateRequest,
    TestConnectionRequest,
    UserCreateRequest,
    UserResponse,
    UserUpdateRequest,
)
from app.models.schema import (
    ApiKey,
    AuditLog,
    Conversation,
    ConversationMessage,
    DataSource,
    Invitation,
    InviteStatus,
    Project,
    ProjectMember,
    ProjectSource,
    SourceType,
    SyncStatus,
    UserRole,
    User,
)

router = APIRouter(prefix="/api")

# Viewers are read-only (docs/wiki/07_api.md): anything that creates, changes,
# syncs or deletes shared sources/projects/uploads needs member or admin.
require_writer = require_role("admin", "member")


def _source_response(details: SourceWithDetails, governance: Any = None) -> SourceResponse:
    from app.config import GovernanceConfig
    from app.governance import awaiting_approval
    from app.secrets import redact_config

    governance = governance or GovernanceConfig()

    s = details.source
    # Redact secret fields (Slack tokens, API keys, etc.) — the UI receives
    # "***" for every credential the operator has configured. Encrypted
    # markers are also redacted so the ciphered blob never reaches the wire.
    safe_config = redact_config(s.config or {}, s.type.value)
    return SourceResponse(
        id=str(s.id),
        name=s.name,
        type=s.type.value,
        config=safe_config,
        sync_status=s.sync_status.value,
        sync_schedule=s.sync_schedule,
        last_sync_at=s.last_sync_at.isoformat() if s.last_sync_at else None,
        last_error=s.last_error,
        document_count=details.document_count,
        project_ids=details.project_ids,
        classification=s.classification or "internal",
        steward_email=s.steward_email,
        purpose=s.purpose,
        approved_at=s.approved_at.isoformat() if s.approved_at else None,
        awaiting_approval=awaiting_approval(s, governance),
        last_reconcile_at=s.last_reconcile_at.isoformat() if s.last_reconcile_at else None,
        last_reconcile_deleted=s.last_reconcile_deleted,
        reconcile_warning=s.reconcile_warning,
    )


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@router.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


NEXUS_VERSION = "0.2.0-beta.1"
GITHUB_REPO = "SilentJMA/DieKG"
_update_cache: dict[str, Any] = {"data": None, "checked_at": 0.0}


def _installed_commit() -> str | None:
    """The commit this install runs, read from the checkout (no git binary needed).

    None when the code is not a git checkout (e.g. inside a container image),
    unless NEXUS_COMMIT says otherwise.
    """
    import os

    if os.environ.get("NEXUS_COMMIT"):
        return os.environ["NEXUS_COMMIT"].strip()
    git_dir = Path(__file__).resolve().parents[3] / ".git"
    try:
        head = (git_dir / "HEAD").read_text().strip()
        if not head.startswith("ref: "):
            return head or None
        ref = head[5:]
        ref_file = git_dir / ref
        if ref_file.is_file():
            return ref_file.read_text().strip() or None
        for line in (git_dir / "packed-refs").read_text().splitlines():
            sha, _, name = line.partition(" ")
            if name == ref:
                return sha
    except OSError:
        pass
    return None


@router.get("/version")
async def version_info(
    request: Request,
    user=Depends(require_role("admin")),
) -> dict[str, Any]:
    """Check current version and whether an update is available."""
    import httpx

    if not request.app.state.settings.app.update_check_enabled:
        # No outbound request at all: the installation asked not to phone out.
        return {
            "current_version": NEXUS_VERSION,
            "latest_version": None,
            "update_available": False,
            "release_url": None,
            "release_date": None,
            "release_name": None,
            "commits_behind": 0,
            "update_command": "./setup.sh update",
            "update_check": "disabled",
        }

    now = time.time()
    cache_ttl = 3600  # re-check at most once per hour
    if _update_cache["data"] and (now - _update_cache["checked_at"]) < cache_ttl:
        return _update_cache["data"]

    result: dict[str, Any] = {
        "current_version": NEXUS_VERSION,
        "latest_version": None,
        "update_available": False,
        "release_url": None,
        "release_date": None,
        "release_name": None,
        # Commits on the main branch that this install does not have yet.
        "commits_behind": 0,
        "update_command": "./setup.sh update",
    }

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest",
                headers={"Accept": "application/vnd.github.v3+json"},
            )
            if resp.status_code == 200:
                data = resp.json()
                latest = data.get("tag_name", "").lstrip("v")
                result["latest_version"] = latest
                result["update_available"] = latest != NEXUS_VERSION
                result["release_url"] = data.get("html_url")
                result["release_date"] = data.get("published_at")
                result["release_name"] = data.get("name")

            # Between releases, compare the running commit with the main branch.
            commit = _installed_commit()
            if commit:
                cmp_resp = await client.get(
                    f"https://api.github.com/repos/{GITHUB_REPO}/compare/{commit}...main",
                    headers={"Accept": "application/vnd.github.v3+json"},
                )
                if cmp_resp.status_code == 200:
                    behind = int(cmp_resp.json().get("ahead_by") or 0)
                    result["commits_behind"] = behind
                    if behind > 0:
                        result["update_available"] = True
    except Exception:
        pass

    _update_cache["data"] = result
    _update_cache["checked_at"] = now
    return result


@router.get("/setup/status")
async def setup_status(request: Request) -> dict[str, Any]:
    """Public endpoint: check if the system has been set up (users exist)."""
    await check_rate_limit_anon(request)
    db: AsyncSession = request.state.db
    result = await db.execute(select(func.count()).select_from(User))
    user_count = result.scalar_one()
    key_result = await db.execute(select(func.count()).select_from(ApiKey))
    key_count = key_result.scalar_one()
    return {
        "has_users": user_count > 0,
        "has_api_keys": key_count > 0,
        "app_name": request.app.state.settings.app.name,
    }


@router.post("/setup/create-admin", status_code=status.HTTP_201_CREATED)
async def setup_create_admin(request: Request) -> dict[str, Any]:
    """One-time public endpoint: create the first admin user and API key.

    Only works when the api_keys table is empty — once any key exists,
    this endpoint returns 403 and is effectively disabled.
    """
    await check_rate_limit_anon(request)
    import secrets as _secrets

    db: AsyncSession = request.state.db

    # One caller at a time: two simultaneous first-run requests must not both
    # pass the check below (the lock is released with the transaction).
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext('nexus-setup-create-admin'))"))
    key_result = await db.execute(select(func.count()).select_from(ApiKey))
    user_result = await db.execute(select(func.count()).select_from(User))
    # Setup is one-time and only for an empty installation: once any account
    # or key exists it stays closed. It never issues a key for an existing
    # account (on a single sign-on install, set auth.bootstrap_admin_email or
    # create the first admin with scripts/bootstrap.py).
    if key_result.scalar_one() > 0 or user_result.scalar_one() > 0:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Setup already completed. Create new keys from Profile → API Keys.",
        )

    user = User(email="admin@nexus.local", name="Admin", role=UserRole.admin)
    db.add(user)
    await db.flush()

    raw_key = f"dk_{_secrets.token_urlsafe(32)}"
    key_hash = _hash_key(raw_key)
    prefix = raw_key[:8] + "..."

    api_key = ApiKey(
        user_id=user.id,
        name="Setup Key",
        key_hash=key_hash,
        key_prefix=prefix,
    )
    db.add(api_key)
    await db.commit()

    return {"key": raw_key, "email": user.email, "name": user.name}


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

    total_docs = await SourcesRepository(db).total_documents()

    return DashboardStatsResponse(
        total_sources=len(sources),
        total_documents=total_docs,
        total_projects=project_count,
        source_health=source_health,
    )


# ---------------------------------------------------------------------------
# Query (SSE streaming)
# ---------------------------------------------------------------------------

# Tokens reserved against the per-user budget when a question starts (about
# one answer's worth: ~5,300 in, ~400 out, plus re-ranking).
QUERY_TOKEN_RESERVE = 6_000


@router.post("/query")
async def query(
    body: QueryRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> StreamingResponse:
    """Execute the search + synthesis pipeline, streaming results via SSE."""
    await check_rate_limit(request, user)
    await check_token_budget(request, user)
    await _check_instance_cost_cap(request)

    settings = request.app.state.settings
    eval_service = request.app.state.eval_service

    # Acceptable-use policy: when the installation requires it, nothing is
    # asked until the user has accepted the current version.
    policy = current_policy(settings)
    if policy.required and not await PolicyRepository(request.state.db).has_accepted(user.id, policy.version):
        raise HTTPException(
            status_code=428,
            detail={
                "code": "policy_acceptance_required",
                "policy_version": policy.version,
                "message": "Accept the acceptable-use policy before asking a question.",
            },
        )

    # Input guardrail — runs after the rate limit (so probing is throttled)
    # and before anything is stored or sent to a provider. A refusal is an
    # SSE `error` event, the same shape the UI already renders for provider
    # failures; the offending text is never persisted in full.
    from app import guardrails
    verdict = guardrails.check_query(body.query, settings.guardrails)
    if verdict.blocked:
        await eval_service.record_blocked(
            user_id=user.id, query=body.query, findings=verdict.findings,
        )
        rule = next((f.rule for f in verdict.findings if f.action == "block"), "guardrail")

        async def _refused():
            yield _sse_event("error", {
                "code": "guardrail_blocked", "rule": rule, "message": verdict.message,
            })
            yield _sse_event("done", {"blocked": True})

        return StreamingResponse(
            _refused(),
            media_type="text/event-stream",
            headers=_SSE_HEADERS,
        )
    query_text = verdict.text

    # Fresh per-request accumulator — every provider `cache.record_usage`
    # call in this task lands here, so we can post the exact totals at end.
    from app import usage
    usage_acc = usage.begin()

    # Reserve a typical question's tokens before any model work, so parallel
    # questions cannot all pass the budget check against the same headroom.
    # Settled to the real figure when the answer ends, however it ends.
    reserved = await check_token_budget(request, user, reserve=QUERY_TOKEN_RESERVE)
    budget_settled = False

    async def _settle_budget(actual: int) -> None:
        nonlocal budget_settled
        if budget_settled:
            return
        budget_settled = True
        delta = int(actual) - int(reserved or 0)
        if delta:
            await track_token_usage(request, str(user.id), delta)

    db: AsyncSession = request.state.db
    conversations_repo = ConversationsRepository(db)

    # What this question may search: the requested projects, narrowed to the
    # ones the user can read. Asking for a project they cannot read is a 403.
    scope = await (await read_scope(db, user, settings)).query_projects(db, body.project_ids)

    if body.conversation_id and getattr(user, "key_project_id", None) is not None:
        try:
            wanted_conv = UUID(str(body.conversation_id))
        except ValueError:
            wanted_conv = None
        if wanted_conv is not None:
            await _ensure_conversation_in_key_scope(db, user, wanted_conv)
    conversation = await conversations_repo.get_or_create(
        user_id=user.id,
        conversation_id=body.conversation_id,
        title=query_text.strip()[:80] or "New conversation",
        project_ids=scope.project_ids,
    )

    history_rows = await conversations_repo.recent_messages(
        conversation.id, limit=HISTORY_TURNS * 2
    )
    history = [{"role": m.role, "content": m.content} for m in history_rows]

    # Personal memory: read only for the person asking, and only if they and
    # the installation have it on. Built before this question is stored.
    personal_context = await _personal_context(
        db, user, settings, query_text, conversation.id, scope,
    )

    await conversations_repo.add_message(conversation.id, "user", query_text)
    await db.commit()

    conversation_id = str(conversation.id)
    orchestrator = request.app.state.query_orchestrator
    pipeline = request.state.search_pipeline

    async def _stream():
        # The stream outlives the request's session scope, so it must end its
        # own transaction however it finishes. Without this a failure between
        # retrieval and the final commit left a connection idle in transaction,
        # holding its locks until the pool recycled it.
        try:
            async for chunk in _events():
                yield chunk
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Query stream failed")
            yield _sse_event("error", {"code": "internal_error", "message": "The answer could not be completed."})
            yield _sse_event("done", {"failed": True})
        finally:
            # A reader who disconnects mid-answer still caused the spend:
            # charge their budget and record whatever the providers reported.
            if not budget_settled:
                spent = sum(e.input_tokens + e.output_tokens + e.cache_read + e.cache_write for e in usage_acc.entries)
                try:
                    asyncio.get_running_loop().create_task(_settle_budget(spent))
                except Exception:
                    logger.debug("token budget settle on cancel failed", exc_info=True)
            if usage_acc.entries:
                try:
                    usage.persist_in_background(
                        request.app.state.session_factory, user_id=user.id, entries=usage_acc.entries,
                    )
                    usage_acc.entries = []
                except Exception:
                    logger.debug("token_usage persist on cancel failed", exc_info=True)
            try:
                await db.rollback()
            except Exception:
                logger.debug("rollback after query stream failed", exc_info=True)

    async def _events():
        yield _sse_event("conversation", {"id": conversation_id, "title": conversation.title})

        answer_parts: list[str] = []
        evidence: list[dict[str, Any]] = []
        findings: list[guardrails.Finding] = list(verdict.findings)
        failed = False
        cached = False
        t_start = time.perf_counter()

        async for evt in orchestrator.query(
            text=query_text,
            project_ids=scope.project_ids,
            restricted=scope.restricted,
            pipeline=pipeline,
            history=history,
            personal_context=personal_context,
            tools=body.tools,
            max_results=body.max_results,
            filters=body.filters,
            is_disconnected=request.is_disconnected,
        ):
            if evt.event == "guardrail":
                # Internal: evidence-stage findings, persisted below.
                for f in evt.data.get("findings", []):
                    findings.append(guardrails.Finding(
                        f.get("stage", "evidence"), f.get("rule", ""),
                        f.get("action", "flag"), f.get("detail", ""),
                    ))
                continue
            yield evt.encode()
            if evt.event == "token":
                answer_parts.append(evt.data.get("text", ""))
            elif evt.event == "evidence":
                evidence = evt.data.get("items", [])
            elif evt.event == "error":
                failed = True
            elif evt.event == "done":
                cached = bool(evt.data.get("cached"))

        latency_ms = int((time.perf_counter() - t_start) * 1000)
        evaluation: dict[str, Any] | None = None
        clean_answer = ""

        try:
            await _record_audit(
                db, user.id, "query", f"conversations/{conversation_id}",
                {"query": query_text, "project_ids": scope.project_ids, "results": len(evidence)},
            )
            assistant_msg = await conversations_repo.add_message(
                conversation.id, "assistant", "".join(answer_parts), citations=evidence
            )
            await db.execute(
                update(Conversation)
                .where(Conversation.id == conversation.id)
                .values(updated_at=func.now())
            )

            # Evaluate the answer: heuristics inline (free), LLM judge queued
            # below. In a savepoint so a scoring bug can never lose the message.
            if not failed and answer_parts:
                from app.query.orchestrator import _extract_related
                clean_answer, _ = _extract_related("".join(answer_parts))
                findings.extend(guardrails.scan_output(clean_answer, settings.guardrails))
                try:
                    async with db.begin_nested():
                        evaluation = await eval_service.record(
                            db,
                            user_id=user.id,
                            conversation_id=conversation.id,
                            message_id=assistant_msg.id,
                            project_ids=body.project_ids,
                            query=query_text,
                            answer=clean_answer,
                            evidence=evidence,
                            cached=cached,
                            latency_ms=latency_ms,
                            findings=findings,
                        )
                    if evaluation is not None:
                        # Read before commit — the row expires afterwards.
                        evaluation = {
                            "id": evaluation.id,
                            "flags": list(evaluation.flags or []),
                            "judge": evaluation.judge_status,
                        }
                except Exception:
                    evaluation = None
                    logger.warning("Answer evaluation failed", exc_info=True)
            elif findings:
                # record_blocked writes in its own session and may add an
                # audit entry. Commit ours first: it holds the audit-chain
                # lock from the entry above, and the two would wait on each
                # other for ever.
                await db.commit()
                await eval_service.record_blocked(
                    user_id=user.id, query=query_text, findings=findings,
                )
            await db.commit()

            # Attribute this query's LLM usage to the calling user with the
            # exact totals the provider callbacks accumulated (see app/usage.py).
            # Fall back to a char-estimate only if no provider recorded — a
            # cache-only query, or an all-local Ollama path that skips the
            # accumulator.
            exact_tokens = usage_acc.total_tokens
            if exact_tokens == 0:
                answer_chars = sum(len(part) for part in answer_parts)
                evidence_chars = sum(len(item.get("content", "")) for item in evidence)
                exact_tokens = max(1, (answer_chars + evidence_chars) // 4)
            try:
                await _settle_budget(exact_tokens)
            except Exception:
                logger.debug("track_token_usage failed", exc_info=True)

            # Durable persistence — one token_usage row per LLM call — plus
            # the process-wide instance $-cap counter update. Fire and forget.
            try:
                session_factory = request.app.state.session_factory
                usage.persist_in_background(
                    session_factory,
                    user_id=user.id,
                    entries=usage_acc.entries,
                )
                usage_acc.entries = []
            except Exception:
                logger.debug("token_usage persist scheduling failed", exc_info=True)
        except Exception:
            logger.exception("Failed to persist query results")

        if evaluation is not None:
            # Lets the UI attach thumbs up / down to this answer.
            yield _sse_event("evaluation", {
                "id": str(evaluation["id"]),
                "flags": evaluation["flags"],
                "judge": evaluation["judge"],
            })
            if evaluation["judge"] == "pending":
                eval_service.schedule_judge(
                    evaluation["id"], query=query_text, answer=clean_answer, evidence=evidence,
                )

    return StreamingResponse(
        _stream(),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )


# no-transform: tells any proxy in the path (the Next.js rewrite, Caddy, nginx)
# not to gzip the stream — compression buffers, and a buffered SSE stream
# arrives all at once instead of token by token.
_SSE_HEADERS = {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}


def _sse_event(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


logger = logging.getLogger(__name__)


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


def _key_scope_allows(project_ids: list | None, user: User) -> bool:
    """A conversation is visible to a project-scoped key only if it searched that project alone."""
    kp = getattr(user, "key_project_id", None)
    if kp is None:
        return True
    searched = [str(p) for p in (project_ids or [])]
    return bool(searched) and all(p == str(kp) for p in searched)


async def _ensure_conversation_in_key_scope(db: AsyncSession, user: User, conversation_id: UUID) -> None:
    if getattr(user, "key_project_id", None) is None:
        return
    from app.repositories.errors import ConversationNotFoundError
    conv = await ConversationsRepository(db).get_for_user(conversation_id, user.id)
    if conv is None or not _key_scope_allows(conv.project_ids, user):
        raise ConversationNotFoundError()


@router.get("/conversations")
async def list_conversations(
    request: Request,
    user: User = Depends(get_current_user),
    limit: int = 50,
) -> list[ConversationSummary]:
    rows = await ConversationsRepository(request.state.db).list_for_user(user.id, limit=limit)
    return [
        _conversation_summary(r.conversation, r.message_count) for r in rows
        if _key_scope_allows(r.conversation.project_ids, user)
    ]


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: UUID,
    request: Request,
    user: User = Depends(get_current_user),
) -> ConversationDetail:
    await _ensure_conversation_in_key_scope(request.state.db, user, conversation_id)
    detail = await ConversationsRepository(request.state.db).get_with_messages(conversation_id, user.id)
    conv, msgs = detail.conversation, detail.messages
    summary = _conversation_summary(conv, len(msgs))

    # Attach each answer's evaluation id + the user's own rating, so the
    # thumbs survive a reload.
    from app.models.schema import QueryEvaluation
    evals: dict[Any, Any] = {}
    if msgs:
        rows = await request.state.db.execute(
            select(QueryEvaluation.message_id, QueryEvaluation.id, QueryEvaluation.feedback)
            .where(QueryEvaluation.message_id.in_([m.id for m in msgs]))
        )
        evals = {r.message_id: r for r in rows.all()}

    return ConversationDetail(
        **summary.model_dump(),
        messages=[
            ConversationMessageResponse(
                id=str(m.id),
                role=m.role,
                content=m.content,
                citations=list(m.citations or []),
                created_at=m.created_at.isoformat() if m.created_at else "",
                evaluation_id=str(evals[m.id].id) if m.id in evals else None,
                feedback=evals[m.id].feedback if m.id in evals else None,
            )
            for m in msgs
        ],
    )


# ---------------------------------------------------------------------------
# Current user
# ---------------------------------------------------------------------------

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
    user: User = Depends(require_account_access),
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

def _notification_prefs(user: User) -> dict[str, bool]:
    return notify.prefs_for(user.preferences)


@router.get("/notifications")
async def list_notifications(
    request: Request,
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    from datetime import datetime, timezone

    db: AsyncSession = request.state.db
    now = datetime.now(timezone.utc)
    read_at_raw = (user.preferences or {}).get("notifications_read_at")
    read_at = datetime.fromisoformat(read_at_raw) if read_at_raw else None

    scope = await read_scope(db, user, request.app.state.settings)
    readable = await scope.readable_source_ids(db)
    stmt = select(DataSource)
    if readable is not None:
        stmt = stmt.where(DataSource.id.in_(readable))
    sources = (await db.execute(stmt)).scalars().all() if readable is None or readable else []
    audit_rows = await AuditRepository(db).recent_for_user(user.id, limit=10)

    items, unread = notify.derive(
        sources=list(sources),
        audit_rows=list(audit_rows),
        prefs=_notification_prefs(user),
        read_at=read_at,
        now=now,
    )
    return {"items": items, "unread": unread}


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
    await _ensure_conversation_in_key_scope(db, user, conversation_id)
    await ConversationsRepository(db).delete(conversation_id, user.id)
    await db.commit()


@router.delete("/conversations/{conversation_id}/messages/{message_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_message(
    conversation_id: UUID,
    message_id: UUID,
    request: Request,
    mode: str = "pair",
    user: User = Depends(get_current_user),
) -> None:
    """Delete message(s). mode=pair deletes the Q+A pair; mode=from truncates from that point."""
    db: AsyncSession = request.state.db
    await _ensure_conversation_in_key_scope(db, user, conversation_id)
    await ConversationsRepository(db).delete_messages(
        conversation_id, message_id, user.id, from_point=(mode == "from"),
    )
    await db.commit()


# ---------------------------------------------------------------------------
# Data Sources
# ---------------------------------------------------------------------------

async def _ensure_source_access(request: Request, user: User, source_id: UUID) -> None:
    """Under project scoping, hide sources the user cannot read (404, not 403)."""
    db: AsyncSession = request.state.db
    scope = await read_scope(db, user, request.app.state.settings)
    if not await scope.can_touch_source(db, source_id):
        raise SourceNotFoundError()


@router.get("/sources")
async def list_sources(
    request: Request,
    user: User = Depends(get_current_user),
) -> list[SourceResponse]:
    db: AsyncSession = request.state.db
    scope = await read_scope(db, user, request.app.state.settings)
    sources = await SourcesRepository(db).list_with_details(await scope.readable_source_ids(db))
    return [_source_response(d, request.app.state.settings.governance) for d in sources]


@router.post("/sources", status_code=status.HTTP_201_CREATED)
async def create_source(
    body: SourceCreateRequest,
    request: Request,
    user: User = Depends(require_writer),
) -> SourceResponse:
    db: AsyncSession = request.state.db
    from app import governance
    rules = request.app.state.settings.governance
    problem = governance.creation_problem(body.classification, body.steward_email, rules)
    if problem:
        raise SourceGovernanceError(problem)
    source = await SourcesRepository(db).create(
        name=body.name, type=body.type, config=body.config, sync_schedule=body.sync_schedule,
        classification=body.classification, steward_email=body.steward_email, purpose=body.purpose,
        # Without the approval rule a new source is usable at once.
        approved=not rules.require_source_approval, approved_by=user.id,
    )
    await _record_audit(db, user.id, "create_source", f"sources/{source.id}", {"name": source.name, "type": source.type.value})
    await db.commit()
    await db.refresh(source)
    return _source_response(
        SourceWithDetails(source=source, document_count=0, project_ids=[]), rules,
    )


@router.put("/sources/{source_id}")
async def update_source(
    source_id: UUID,
    body: SourceUpdateRequest,
    request: Request,
    user: User = Depends(require_writer),
) -> SourceResponse:
    await _ensure_source_access(request, user, source_id)
    db: AsyncSession = request.state.db
    repo = SourcesRepository(db)
    from app import governance
    rules = request.app.state.settings.governance
    if body.classification is not None and body.classification not in governance.CLASSIFICATIONS:
        raise SourceGovernanceError(
            f"Classification must be one of: {', '.join(governance.CLASSIFICATIONS)}."
        )
    await repo.update(
        source_id, name=body.name, config=body.config, sync_schedule=body.sync_schedule,
        classification=body.classification, steward_email=body.steward_email, purpose=body.purpose,
        reapprove_on_change=rules.require_source_approval,
    )
    # Field names only -- config values may hold credentials.
    changed = [
        f for f in ("name", "config", "sync_schedule", "classification", "steward_email", "purpose")
        if getattr(body, f) is not None
    ]
    await _record_audit(db, user.id, "update_source", f"sources/{source_id}", {"fields": changed})
    await db.commit()
    return _source_response(await repo.get_with_details(source_id), rules)


@router.post("/sources/{source_id}/sync")
async def sync_source(
    source_id: UUID,
    request: Request,
    user: User = Depends(require_writer),
) -> dict[str, str]:
    await _ensure_source_access(request, user, source_id)
    db: AsyncSession = request.state.db
    source = await SourcesRepository(db).get(source_id)
    if source is None:
        raise SourceNotFoundError()
    if source.sync_status == SyncStatus.running:
        raise SyncInProgressError()
    from app import governance
    if governance.awaiting_approval(source, request.app.state.settings.governance):
        raise SourceAwaitingApprovalError()

    # Fail fast with an actionable message instead of a sync that errors mid-way.
    problems = provider_readiness(request.app.state.settings.providers)
    needed = ["embed"] + (["distill"] if source.type.value == "slack" else [])
    blocking = [problems[c] for c in needed if c in problems]
    if blocking:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="LLM providers are not set up: " + " ".join(blocking)
            + " Configure them in Settings → LLM Providers before syncing.",
        )

    await _record_audit(db, user.id, "sync_source", f"sources/{source.id}", {"name": source.name})
    await db.commit()

    scheduler: "SyncScheduler" = request.app.state.scheduler
    import asyncio
    asyncio.create_task(scheduler._sync_source(source.id, source.type.value, trigger="manual"))
    return {"status": "started"}


@router.post("/sources/{source_id}/reconcile")
async def reconcile_source(
    source_id: UUID,
    request: Request,
    force: bool = False,
    admin: User = Depends(require_role("admin")),
) -> dict[str, Any]:
    """Remove indexed documents that no longer exist at the source.

    ``force=true`` lifts the limit on how much of a source one pass may remove.
    Answers ``409`` while the source is syncing.
    """
    db: AsyncSession = request.state.db
    source = await SourcesRepository(db).get(source_id)
    if source is None:
        raise SourceNotFoundError()
    if source.sync_status == SyncStatus.running:
        raise SyncInProgressError()
    # The scheduler works in its own transaction and records the audit entry;
    # end this one first so it holds nothing while the source is listed.
    admin_id = admin.id
    await db.rollback()
    scheduler: "SyncScheduler" = request.app.state.scheduler
    result = await scheduler.reconcile_source(source_id, force=force, trigger="manual", actor_id=admin_id)
    return result.as_dict()


@router.post("/sources/{source_id}/approve")
async def approve_source(
    source_id: UUID,
    request: Request,
    admin: User = Depends(require_role("admin")),
) -> SourceResponse:
    """Approve indexing this source. Refused above the installation's maximum classification."""
    from app import governance

    db: AsyncSession = request.state.db
    repo = SourcesRepository(db)
    source = await repo.get(source_id)
    if source is None:
        raise SourceNotFoundError()
    problem = governance.approval_problem(source, request.app.state.settings.governance)
    if problem:
        raise SourceGovernanceError(problem)
    await repo.approve(source_id, approved_by=admin.id)
    await _record_audit(
        db, admin.id, "source_approved", f"sources/{source_id}",
        {"name": source.name, "classification": source.classification},
    )
    await db.commit()
    return _source_response(await repo.get_with_details(source_id), request.app.state.settings.governance)


@router.post("/sources/test-connection")
async def test_source_connection(
    body: TestConnectionRequest,
    request: Request,
    user: User = Depends(require_writer),
) -> dict[str, Any]:
    """Test a source connection before (or after) saving.

    When ``source_id`` is given, redacted secrets ("***") in the submitted
    config are filled in from the stored, decrypted credentials — so an
    existing source can be re-validated without retyping its token.
    """
    from app.connectors.validate import validate_source
    from app.secrets import (
        decrypt_config,
        merge_config_for_update,
        reuses_secret_at_new_endpoint,
    )

    config = dict(body.config or {})
    source_type = body.type
    if body.source_id:
        await _ensure_source_access(request, user, UUID(body.source_id))
        source = await SourcesRepository(request.state.db).get(UUID(body.source_id))
        if source is None:
            raise SourceNotFoundError()
        source_type = source.type.value
        stored = source.config or {}
        # Never send a stored credential to an endpoint other than the one it
        # was saved for: the caller would receive it at their own host.
        if config and reuses_secret_at_new_endpoint(config, stored, source_type):
            raise CredentialReentryRequiredError()
        merged = merge_config_for_update(config, stored, source_type) if config else stored
        config = decrypt_config(merged, source_type)
    return await validate_source(source_type, config)


@router.post("/sources/{source_id}/validate")
async def validate_saved_source(
    source_id: UUID,
    request: Request,
    user: User = Depends(require_writer),
) -> dict[str, Any]:
    """Run the connection checks against a saved source's stored credentials."""
    await _ensure_source_access(request, user, source_id)
    from app.connectors.validate import validate_source
    from app.secrets import decrypt_config

    source = await SourcesRepository(request.state.db).get(source_id)
    if source is None:
        raise SourceNotFoundError()
    source_type = source.type.value
    return await validate_source(source_type, decrypt_config(source.config or {}, source_type))


@router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_source(
    source_id: UUID,
    request: Request,
    user: User = Depends(require_writer),
) -> None:
    await _ensure_source_access(request, user, source_id)
    db: AsyncSession = request.state.db
    project_ids = [str(p) for p in await db.scalars(
        select(ProjectSource.project_id).where(ProjectSource.source_id == source_id)
    )]
    source = await SourcesRepository(db).delete(source_id)
    await _record_audit(db, user.id, "delete_source", f"sources/{source_id}", {"name": source.name})
    await db.commit()
    # Cached answers may quote the deleted source: invalidate them.
    await answer_cache.bump_project_generation(project_ids)


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------

def _project_response(pwc: ProjectWithCounts, *, can_edit: bool = True) -> ProjectResponse:
    p = pwc.project
    return ProjectResponse(
        id=str(p.id),
        name=p.name,
        description=p.description,
        created_at=p.created_at.isoformat() if p.created_at else "",
        member_count=pwc.member_count,
        source_count=pwc.source_count,
        can_edit=can_edit,
    )


@router.get("/projects")
async def list_projects(
    request: Request,
    user: User = Depends(get_current_user),
) -> list[ProjectResponse]:
    repo = ProjectsRepository(request.state.db)
    editable = await repo.editable_project_ids(user)
    scope = await read_scope(request.state.db, user, request.app.state.settings)
    return [
        _project_response(p, can_edit=editable is None or p.project.id in editable)
        for p in await repo.list_with_counts()
        if scope.can_read_project(p.project.id)
    ]


@router.post("/projects", status_code=status.HTTP_201_CREATED)
async def create_project(
    body: ProjectCreateRequest,
    request: Request,
    user: User = Depends(require_writer),
) -> ProjectResponse:
    db: AsyncSession = request.state.db
    project = await ProjectsRepository(db).create(
        name=body.name, description=body.description, created_by=user.id
    )
    await _record_audit(db, user.id, "create_project", f"projects/{project.id}", {"name": project.name})
    await db.commit()
    await db.refresh(project)
    return _project_response(ProjectWithCounts(project=project, member_count=1, source_count=0))


@router.put("/projects/{project_id}")
async def update_project(
    project_id: UUID,
    body: ProjectUpdateRequest,
    request: Request,
    user: User = Depends(require_writer),
) -> ProjectResponse:
    db: AsyncSession = request.state.db
    repo = ProjectsRepository(db)
    await repo.ensure_editable_by(project_id, user)
    await repo.update(project_id, name=body.name, description=body.description)
    await db.commit()
    return _project_response(await repo.get_with_counts(project_id))


@router.get("/projects/{project_id}/sources")
async def list_project_sources(
    project_id: UUID,
    request: Request,
    user: User = Depends(get_current_user),
) -> list[SourceResponse]:
    (await read_scope(request.state.db, user, request.app.state.settings)).ensure_project(project_id)
    sources = await SourcesRepository(request.state.db).list_for_project(project_id)
    return [_source_response(d, request.app.state.settings.governance) for d in sources]


@router.put("/projects/{project_id}/sources")
async def set_project_sources(
    project_id: UUID,
    body: ProjectSourceRequest,
    request: Request,
    user: User = Depends(require_writer),
) -> dict[str, Any]:
    db: AsyncSession = request.state.db
    repo = ProjectsRepository(db)
    await repo.ensure_editable_by(project_id, user)
    # Linking a source into a project exposes it to the project's readers, so
    # the caller must be allowed to see each source first.
    for sid in body.source_ids:
        await _ensure_source_access(request, user, UUID(str(sid)))
    count = await repo.set_sources(project_id, body.source_ids)
    await db.commit()
    await answer_cache.bump_project_generation([str(project_id)])
    return {"status": "ok", "source_count": count}


@router.post("/projects/{project_id}/sources/{source_id}")
async def add_source_to_project(
    project_id: UUID,
    source_id: UUID,
    request: Request,
    user: User = Depends(require_writer),
) -> dict[str, str]:
    db: AsyncSession = request.state.db
    repo = ProjectsRepository(db)
    await repo.ensure_editable_by(project_id, user)
    await _ensure_source_access(request, user, source_id)
    linked = await repo.add_source(project_id, source_id)
    if not linked:
        return {"status": "already_linked"}
    await db.commit()
    await answer_cache.bump_project_generation([str(project_id)])
    return {"status": "linked"}


@router.delete("/projects/{project_id}/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def remove_source_from_project(
    project_id: UUID,
    source_id: UUID,
    request: Request,
    user: User = Depends(require_writer),
) -> None:
    db: AsyncSession = request.state.db
    repo = ProjectsRepository(db)
    await repo.ensure_editable_by(project_id, user)
    await repo.remove_source(project_id, source_id)
    await db.commit()
    await answer_cache.bump_project_generation([str(project_id)])


@router.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_project(
    project_id: UUID,
    request: Request,
    user: User = Depends(require_writer),
) -> None:
    db: AsyncSession = request.state.db
    repo = ProjectsRepository(db)
    await repo.ensure_editable_by(project_id, user)
    project = await repo.delete(project_id)
    await _record_audit(db, user.id, "delete_project", f"projects/{project_id}", {"name": project.name})
    await db.commit()


# ---------------------------------------------------------------------------
# Audit Log & Recent Queries
# ---------------------------------------------------------------------------

@router.get("/queries/recent")
async def recent_queries(
    request: Request,
    user: User = Depends(get_current_user),
    limit: int = 10,
) -> list[AuditLogResponse]:
    """Recent questions: your own, or everyone's for an administrator."""
    db: AsyncSession = request.state.db
    # With identities hidden, an administrator's "recent questions" are their
    # own as well: the list would otherwise show what individuals typed.
    from app.privacy import pseudonymizer
    sees_all = user.role.value == "admin" and not pseudonymizer(request.app.state.settings).enabled
    only_user = None if sees_all else user.id
    rows = await AuditRepository(db).recent_queries(limit, user_id=only_user)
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
    user: User = Depends(require_role("admin")),
    limit: int = 50,
    offset: int = 0,
) -> list[AuditLogResponse]:
    db: AsyncSession = request.state.db
    rows = await AuditRepository(db).list_all(limit, offset)
    from app.privacy import pseudonymizer
    p = pseudonymizer(request.app.state.settings)
    return [
        AuditLogResponse(
            id=str(r.id),
            action=r.action,
            resource=r.resource,
            # A recorded reveal keeps its reason; everything else loses
            # addresses and typed text when identities are hidden.
            details=(r.details or {}) if r.action == "privacy_reveal" else p.scrub(r.details),
            created_at=r.created_at.isoformat(),
            user=p.label(r.user_id, email),
        )
        for r, email in rows
    ]


# ---------------------------------------------------------------------------
# Audit trail integrity
# ---------------------------------------------------------------------------

@router.get("/admin/audit/verify")
async def verify_audit_chain(request: Request, admin: User = Depends(require_role("admin"))) -> dict[str, Any]:
    """Check that no audit entry was changed or removed since the last retention checkpoint."""
    from app import audit_chain, audit_sink

    status_ = await audit_chain.verify(request.state.db)
    sink = audit_sink.current()
    return {**status_.as_dict(), "sink": sink.kind, "sink_dropped": sink.dropped}


@router.get("/admin/compliance/report")
async def compliance_report(
    request: Request,
    format: Literal["json", "md"] = "json",
    admin: User = Depends(require_role("admin")),
):
    """What this installation is configured to do, checked against the strict profile.

    ``format=md`` returns Markdown for a record of processing. Neither form
    contains a credential, an e-mail address or any question or document text.
    """
    from fastapi.responses import PlainTextResponse

    from app import compliance

    report = await compliance.build_report(request.state.db, request.app.state.settings)
    if format == "md":
        return PlainTextResponse(
            compliance.render_markdown(report), media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="nexus-compliance-report.md"'},
        )
    return report


# ---------------------------------------------------------------------------
# Self-service history deletion
# ---------------------------------------------------------------------------

class _ConfirmDelete(BaseModel):
    confirm: Literal[True]


@router.delete("/me/conversations")
async def delete_my_conversations(
    body: _ConfirmDelete, request: Request, user: User = Depends(require_account_access),
) -> dict[str, int]:
    """Delete all of the caller's conversations. Requires ``{"confirm": true}``."""
    db: AsyncSession = request.state.db
    removed = await ConversationsRepository(db).delete_all_for_user(user.id)
    # The count only: what was deleted is not written back into the log.
    await _record_audit(db, user.id, "delete_my_history", "conversations", {"count": removed})
    await db.commit()
    return {"deleted": removed}


# ---------------------------------------------------------------------------
# Personal memory (private to each person; there is no administrator view)
# ---------------------------------------------------------------------------

async def _personal_context(db, user: User, settings: Any, question: str, conversation_id, scope) -> str | None:
    from app.repositories.memory import MemoryRepository, memory_active, prompt_section

    if not memory_active(settings, user):
        return None
    cfg = settings.memory
    repo = MemoryRepository(db, user.id)
    notes = await repo.notes()
    episodes = []
    if cfg.episodic:
        readable = set(scope.project_ids) if scope.restricted else None
        episodes = await repo.episodes(
            question, exclude_conversation=conversation_id, readable_projects=readable,
            limit=cfg.episodic_results, max_chars=cfg.episodic_max_chars,
        )
    return prompt_section(notes, episodes)


def _memory_payload(request: Request, user: User, notes: list) -> dict[str, Any]:
    from app.repositories.memory import PREFERENCE_KEY

    cfg = request.app.state.settings.memory
    return {
        "available": bool(cfg.enabled),
        "enabled": bool((user.preferences or {}).get(PREFERENCE_KEY) is True),
        "episodic": bool(cfg.episodic),
        "max_notes": cfg.max_notes,
        "max_note_chars": cfg.max_note_chars,
        "retention_days": cfg.retention_days,
        "notes": [
            {"id": str(n.id), "content": n.content, "created_at": n.created_at.isoformat() if n.created_at else ""}
            for n in notes
        ],
    }


@router.get("/me/memory")
async def get_my_memory(request: Request, user: User = Depends(require_account_access)) -> dict[str, Any]:
    """The caller's own memory. Nobody else's memory is reachable from any endpoint."""
    from app.repositories.memory import MemoryRepository

    return _memory_payload(request, user, await MemoryRepository(request.state.db, user.id).notes())


@router.put("/me/memory")
async def set_my_memory(request: Request, body: dict[str, Any], user: User = Depends(require_account_access)) -> dict[str, Any]:
    """Turn the caller's memory on or off. Turning it off also deletes the notes."""
    from app.repositories.memory import PREFERENCE_KEY, MemoryRepository

    db: AsyncSession = request.state.db
    enabled = bool(body.get("enabled"))
    if enabled and not request.app.state.settings.memory.enabled:
        raise HTTPException(status_code=409, detail="Memory is switched off for this installation.")
    repo = MemoryRepository(db, user.id)
    removed = 0 if enabled else await repo.clear()
    prefs = dict(user.preferences or {})
    prefs[PREFERENCE_KEY] = enabled
    user.preferences = prefs
    await _record_audit(db, user.id, "memory_enabled" if enabled else "memory_disabled", "me/memory",
                        {} if enabled else {"notes_deleted": removed})
    await db.commit()
    return _memory_payload(request, user, await repo.notes())


@router.post("/me/memory/notes", status_code=status.HTTP_201_CREATED)
async def add_my_memory_note(request: Request, body: dict[str, Any], user: User = Depends(require_account_access)) -> dict[str, Any]:
    from app import guardrails
    from app.repositories.memory import MemoryRepository, memory_active

    settings = request.app.state.settings
    if not memory_active(settings, user):
        raise HTTPException(status_code=409, detail="Turn memory on in your profile first.")
    # Notes reach a model: secrets are redacted and override attempts refused,
    # exactly as for a question.
    verdict = guardrails.check_query(str(body.get("content") or ""), settings.guardrails)
    if verdict.blocked:
        raise HTTPException(status_code=400, detail="This note looks like an instruction to the assistant and was not saved.")
    content = verdict.text
    db: AsyncSession = request.state.db
    note = await MemoryRepository(db, user.id).add(
        content, max_notes=settings.memory.max_notes, max_chars=settings.memory.max_note_chars,
    )
    await db.commit()
    return {"id": str(note.id), "content": note.content, "created_at": note.created_at.isoformat() if note.created_at else ""}


@router.delete("/me/memory/notes/{note_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_my_memory_note(note_id: UUID, request: Request, user: User = Depends(require_account_access)) -> None:
    from app.repositories.memory import MemoryRepository

    db: AsyncSession = request.state.db
    await MemoryRepository(db, user.id).delete(note_id)
    await db.commit()


@router.delete("/me/memory/notes")
async def clear_my_memory(request: Request, user: User = Depends(require_account_access)) -> dict[str, int]:
    from app.repositories.memory import MemoryRepository

    db: AsyncSession = request.state.db
    removed = await MemoryRepository(db, user.id).clear()
    await db.commit()
    return {"deleted": removed}


# ---------------------------------------------------------------------------
# Data-subject export
# ---------------------------------------------------------------------------

async def _export_response(request: Request, actor: User, subject_id: UUID) -> Response:
    from datetime import date

    from app.api.ratelimit import enforce_action_limit
    from app.repositories.export import UserExport
    from app.repositories.users import user_pseudonym

    await enforce_action_limit(
        request, f"export:{actor.id}", limit=5, window_seconds=3600, what="exports",
    )
    db: AsyncSession = request.state.db
    document = await UserExport(db).build(subject_id)
    if document is None:
        from app.repositories.errors import UserNotFoundError
        raise UserNotFoundError()
    pseudonym = user_pseudonym(subject_id)
    await _record_audit(db, actor.id, "export_user_data", f"users/{pseudonym}", {})
    await db.commit()
    document["exported_at"] = datetime.now(timezone.utc).isoformat()
    return Response(
        content=json.dumps(document, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="nexus-export-{pseudonym}-{date.today().isoformat()}.json"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/me/export")
async def export_my_data(request: Request, user: User = Depends(require_account_access)) -> Response:
    """Everything the system holds about the caller, as one JSON document."""
    return await _export_response(request, user, user.id)


@router.get("/admin/users/{user_id}/export")
async def export_user_data(
    user_id: UUID, request: Request, admin: User = Depends(require_role("admin")),
) -> Response:
    """The same document for any user (administrators only)."""
    return await _export_response(request, admin, user_id)


# ---------------------------------------------------------------------------
# Transparency: AI notice, privacy notice, acceptable-use policy
# ---------------------------------------------------------------------------

@router.get("/policy")
async def get_policy(request: Request, user: User = Depends(get_current_user)) -> dict[str, Any]:
    """What the user is told and asked to accept, and whether they have."""
    policy = current_policy(request.app.state.settings)
    accepted = await PolicyRepository(request.state.db).has_accepted(user.id, policy.version)
    return {
        "ai_notice": policy.ai_notice,
        "privacy_notice_url": policy.privacy_notice_url,
        "acceptable_use": policy.acceptable_use,
        "policy_version": policy.version,
        "required": policy.required,
        "accepted": accepted,
    }


@router.post("/me/policy-acceptance")
async def accept_policy(
    request: Request,
    body: dict[str, Any] | None = None,
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Record that the caller accepts the current policy version."""
    policy = current_policy(request.app.state.settings)
    seen = (body or {}).get("policy_version")
    if seen and seen != policy.version:
        raise HTTPException(status_code=409, detail="The policy changed. Read the current version and accept again.")
    db: AsyncSession = request.state.db
    if await PolicyRepository(db).accept(user.id, policy.version):
        await _record_audit(db, user.id, "policy_accepted", "policy", {"policy_version": policy.version})
    await db.commit()
    return {"policy_version": policy.version, "accepted": True}


@router.get("/admin/policy-acceptances")
async def list_policy_acceptances(
    request: Request,
    admin: User = Depends(require_role("admin")),
) -> dict[str, Any]:
    """Per-user acceptance of the current policy version, and the share."""
    policy = current_policy(request.app.state.settings)
    report = await PolicyRepository(request.state.db).coverage(policy.version)
    return {**report, "required": policy.required}


async def _record_audit(
    db: AsyncSession,
    user_id: UUID | None,
    action: str,
    resource: str,
    details: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> None:
    """Insert an audit log entry (thin wrapper over AuditRepository)."""
    await AuditRepository(db).record(user_id, action, resource, details, ip_address)


# ---------------------------------------------------------------------------
# API Keys
# ---------------------------------------------------------------------------

@router.get("/keys")
async def list_api_keys(
    request: Request,
    user: User = Depends(require_account_access),
) -> list[ApiKeyResponse]:
    db: AsyncSession = request.state.db
    keys = await ApiKeysRepository(db).list_for_user(user.id)
    return [
        ApiKeyResponse(
            id=str(k.id),
            name=k.name,
            key_prefix=k.key_prefix,
            created_at=k.created_at.isoformat(),
            last_used_at=k.last_used_at.isoformat() if k.last_used_at else None,
            expires_at=k.expires_at.isoformat() if k.expires_at else None,
        )
        for k in keys
    ]


@router.post("/keys", status_code=status.HTTP_201_CREATED)
async def create_api_key(
    body: ApiKeyCreateRequest,
    request: Request,
    user: User = Depends(require_account_access),
) -> ApiKeyCreateResponse:
    import secrets

    db: AsyncSession = request.state.db
    auth_cfg = request.app.state.settings.auth
    if not auth_cfg.allow_api_keys:
        raise HTTPException(status_code=403, detail="API key authentication is disabled by an administrator")
    if auth_cfg.require_project_scope and not getattr(body, "project_id", None):
        raise HTTPException(status_code=400, detail="API keys must be scoped to a project")
    from datetime import timedelta

    from app.repositories.api_keys import key_lifetime_days
    lifetime = key_lifetime_days(body.expires_in_days, auth_cfg.api_key_max_age_days)
    raw_key = f"dk_{secrets.token_urlsafe(32)}"
    key_hash = _hash_key(raw_key)
    prefix = raw_key[:8] + "..."

    api_key = await ApiKeysRepository(db).create(
        user_id=user.id,
        name=body.name,
        key_hash=key_hash,
        key_prefix=prefix,
        project_id=UUID(body.project_id) if body.project_id else None,
        expires_at=(
            datetime.now(timezone.utc) + timedelta(days=lifetime) if lifetime else None
        ),
    )
    await _record_audit(db, user.id, "create_key", f"api_keys/{api_key.id}", {"name": body.name})
    await db.commit()
    await db.refresh(api_key)

    return ApiKeyCreateResponse(
        id=str(api_key.id),
        name=api_key.name,
        key=raw_key,
        key_prefix=prefix,
        created_at=api_key.created_at.isoformat(),
        expires_at=api_key.expires_at.isoformat() if api_key.expires_at else None,
    )


@router.delete("/keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def revoke_api_key(
    key_id: UUID,
    request: Request,
    user: User = Depends(require_account_access),
) -> None:
    db: AsyncSession = request.state.db
    try:
        api_key = await ApiKeysRepository(db).delete(key_id, user.id)
    except ApiKeyNotFoundError:
        raise HTTPException(status_code=404, detail="API key not found")
    await _record_audit(db, user.id, "revoke_key", f"api_keys/{key_id}", {"name": api_key.name})
    await db.commit()


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

@router.get("/providers/status")
async def providers_status(
    request: Request,
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Whether each LLM capability is usable, so the UI can warn before syncs/queries fail."""
    problems = provider_readiness(request.app.state.settings.providers)
    return {"ready": not problems, "problems": problems}


@router.get("/settings")
async def get_settings(
    request: Request,
    user: User = Depends(get_current_user),
) -> SettingsResponse:
    return SettingsStore.view(request.app.state.settings, _notification_prefs(user))


_EMBEDDING_TABLES = ["slack_embeddings", "code_embeddings", "wiki_embeddings", "custom_embeddings"]


async def _resize_embedding_columns(engine: Any, new_dim: int) -> None:
    """ALTER the vector columns to a new dimension, clearing incompatible rows and rebuilding indexes."""
    from sqlalchemy import text as sql_text
    view_sql = (
        "CREATE VIEW embeddings_unified AS "
        + " UNION ALL ".join(
            f"SELECT id, source_id, source_ref, embedding, content, raw_summary, metadata, "
            f"created_at, updated_at, '{t.split('_')[0]}' AS source_type, content_tsv FROM {t}"
            for t in _EMBEDDING_TABLES
        )
    )
    async with engine.begin() as conn:
        await conn.execute(sql_text("DROP VIEW IF EXISTS embeddings_unified"))
        for table in _EMBEDDING_TABLES:
            await conn.execute(sql_text(f"DROP INDEX IF EXISTS ix_{table}_embedding_hnsw"))
            await conn.execute(sql_text(f"DELETE FROM {table}"))
            await conn.execute(sql_text(f"ALTER TABLE {table} ALTER COLUMN embedding TYPE vector({new_dim})"))
            await conn.execute(sql_text(
                f"CREATE INDEX ix_{table}_embedding_hnsw ON {table} "
                f"USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
            ))
        await conn.execute(sql_text(view_sql))
    logger.info("Resized embedding columns to %d dimensions", new_dim)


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

    # Refuse a provider the installation's policy forbids before anything is written.
    from app.providers import policy as provider_policy
    current = request.app.state.settings.providers
    for cap, change in (body.providers or {}).items():
        if not isinstance(change, dict) or not hasattr(current, cap):
            continue
        existing = getattr(current, cap)
        reason = provider_policy.problem(
            change.get("provider", existing.provider), change.get("base_url", existing.base_url),
        )
        if reason:
            raise HTTPException(status_code=422, detail=reason)

    config_path = Path(os.environ.get("DK_CONFIG_PATH", "../config.yaml")).resolve()
    try:
        SettingsStore(config_path).apply(body)
    except FileNotFoundError:
        raise HTTPException(status_code=500, detail="Config file not found")

    old_dim = request.app.state.settings.providers.embedding_dim
    new_settings = load_settings()
    request.app.state.settings = new_settings
    ingest_policy.configure(new_settings.ingestion)
    request.app.state.scheduler.governance = new_settings.governance
    request.app.state.scheduler.sync_config = new_settings.sync
    request.app.state.scheduler.ingestion = new_settings.ingestion
    from app import audit_sink
    audit_sink.configure(new_settings)

    if body.providers or body.search:
        new_registry = ProviderRegistry(new_settings.providers)
        old_registry = request.app.state.provider_registry
        request.app.state.provider_registry = new_registry
        # Long-lived components captured the startup registry; repoint them so
        # provider changes apply without a restart.
        request.app.state.scheduler._registry = new_registry
        request.app.state.query_orchestrator._registry = new_registry
        request.app.state.query_orchestrator._settings = new_settings
        session_factory = request.app.state.session_factory
        request.app.state.search_pipeline_factory = lambda db: __import__(
            "app.search.pipeline", fromlist=["SearchPipeline"]
        ).SearchPipeline(
            db, new_registry, new_settings.search, session_factory=session_factory,
            graph_enabled=new_settings.graph.enabled,
        )
        await old_registry.close()

    new_dim = new_settings.providers.embedding_dim
    if new_dim != old_dim:
        await _resize_embedding_columns(request.app.state.engine, new_dim)

    await _record_audit(
        request.state.db, user.id, "update_settings", "settings",
        {
            "sections": [k for k in ("app", "providers", "search", "server", "auth") if getattr(body, k)],
            # Which settings changed, never their values (some are secrets).
            "keys": sorted(
                f"{section}.{key}"
                for section in ("app", "providers", "search", "server", "auth")
                for key in (getattr(body, section) or {})
            ),
        },
    )
    await request.state.db.commit()

    return await get_settings(request, user)


@router.post("/settings/test-provider")
async def test_provider(
    body: ProviderTestRequest,
    request: Request,
    user: User = Depends(require_role("admin")),
) -> dict[str, Any]:
    """Make a tiny real call against a provider/model to verify the configuration."""
    import asyncio
    import time

    from app.providers.registry import _PROVIDER_CLASSES

    cls = _PROVIDER_CLASSES.get(body.provider)
    if cls is None:
        return {"ok": False, "error": f"Unknown provider '{body.provider}'"}
    from app.providers import policy as provider_policy
    not_allowed = provider_policy.problem(body.provider, body.base_url)
    if not_allowed:
        return {"ok": False, "error": not_allowed}

    settings = request.app.state.settings
    api_key = body.api_key
    if SettingsStore.is_secret_placeholder(api_key):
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


@router.post("/settings/provider-models")
async def list_provider_models(
    body: ProviderModelsRequest,
    request: Request,
    user: User = Depends(require_role("admin")),
) -> dict[str, Any]:
    """Fetch the live list of models a provider exposes, so they can be picked from a list.

    Reuses the stored credential when the submitted key is a redacted placeholder.
    """
    from app.providers.registry import _PROVIDER_CLASSES

    cls = _PROVIDER_CLASSES.get(body.provider)
    if cls is None:
        return {"ok": False, "models": [], "error": f"Unknown provider '{body.provider}'"}
    from app.providers import policy as provider_policy
    not_allowed = provider_policy.problem(body.provider, body.base_url)
    if not_allowed:
        return {"ok": False, "models": [], "error": not_allowed}

    settings = request.app.state.settings
    api_key = body.api_key
    if SettingsStore.is_secret_placeholder(api_key):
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

def _user_response(user: User, api_key_count: int, last_active_at: Any) -> UserResponse:
    return UserResponse(
        id=str(user.id),
        email=user.email,
        name=user.name,
        role=user.role.value if hasattr(user.role, "value") else str(user.role),
        created_at=user.created_at.isoformat() if user.created_at else "",
        api_key_count=api_key_count,
        last_active_at=last_active_at.isoformat() if last_active_at else None,
        rate_limit_override=user.rate_limit_override,
        token_budget_override=user.token_budget_override,
    )


@router.get("/users")
async def list_users(
    request: Request,
    admin: User = Depends(require_role("admin")),
) -> list[UserResponse]:
    users = await UsersRepository(request.state.db).list_with_stats()
    return [_user_response(r.user, r.api_key_count, r.last_active_at) for r in users]


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user(
    body: UserCreateRequest,
    request: Request,
    admin: User = Depends(require_role("admin")),
) -> UserResponse:
    db: AsyncSession = request.state.db
    user = await UsersRepository(db).create(email=body.email, name=body.name, role=body.role)
    await _record_audit(db, admin.id, "create_user", f"users/{user.id}", {"email": user.email, "role": body.role})
    await db.commit()
    await db.refresh(user)
    return _user_response(user, api_key_count=0, last_active_at=None)


@router.patch("/users/{user_id}")
async def update_user(
    user_id: UUID,
    body: UserUpdateRequest,
    request: Request,
    admin: User = Depends(require_role("admin")),
) -> UserResponse:
    db: AsyncSession = request.state.db
    repo = UsersRepository(db)
    # Distinguish "field omitted" (leave untouched) from "field sent as null"
    # (clear the override) via Pydantic's `model_fields_set`.
    sent = body.model_fields_set
    before = await repo.get(user_id)
    role_before = before.role.value if before is not None else None
    target = await repo.update(
        user_id,
        name=body.name,
        role=body.role,
        rate_limit_override=body.rate_limit_override,
        token_budget_override=body.token_budget_override,
        clear_rate_limit_override=(
            "rate_limit_override" in sent and body.rate_limit_override is None
        ),
        clear_token_budget_override=(
            "token_budget_override" in sent and body.token_budget_override is None
        ),
    )
    if body.role is not None and body.role != role_before:
        await _record_audit(
            db, admin.id, "role_changed", f"users/{user_id}", {"from": role_before, "to": body.role},
        )
        # A changed role takes effect now, not when the browser session ends.
        from app.repositories.sessions import SessionsRepository
        if await SessionsRepository(db).revoke_for_user(user_id):
            await _record_audit(db, admin.id, "session_revoked", f"users/{user_id}", {"by": "role_change"})
    audit_fields = {
        "name": body.name,
        "role": body.role,
        "rate_limit_override": body.rate_limit_override,
        "token_budget_override": body.token_budget_override,
    }
    await _record_audit(
        db, admin.id, "update_user", f"users/{user_id}",
        {k: v for k, v in audit_fields.items() if k in sent},
    )
    await db.commit()
    await db.refresh(target)
    api_key_count, last_active_at = await repo.stats_for(user_id)
    return _user_response(target, api_key_count, last_active_at)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_user(
    user_id: UUID,
    request: Request,
    admin: User = Depends(require_role("admin")),
) -> None:
    db: AsyncSession = request.state.db
    """Erase a user and their data (see UsersRepository.erase for what goes)."""
    receipt = await UsersRepository(db).erase(
        user_id, acting_user_id=admin.id, settings=request.app.state.settings,
    )
    # The audit entry names a pseudonym, never the address that was just erased.
    await _record_audit(
        db, admin.id, "erase_user", f"users/{receipt.pseudonym}", {"removed": receipt.counts},
    )
    await db.commit()
    from app.api.ratelimit import forget_user
    await forget_user(request, user_id)


# ---------------------------------------------------------------------------
# Invitations (admin)
# ---------------------------------------------------------------------------

_INVITE_TTL_DAYS = 7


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


def _invite_policy(request: Request) -> InvitePolicy:
    """Build the invite policy from instance auth config."""
    auth_cfg = request.app.state.settings.auth
    ttl_days = getattr(auth_cfg, "invite_expiry_days", _INVITE_TTL_DAYS) or _INVITE_TTL_DAYS
    allowed = frozenset(
        d.strip().lower().lstrip("@")
        for d in getattr(auth_cfg, "invite_allowed_domains", []) or []
        if d.strip()
    )
    return InvitePolicy(ttl_days=ttl_days, allowed_domains=allowed)


@router.get("/invitations")
async def list_invitations(
    request: Request,
    admin: User = Depends(require_role("admin")),
    status_filter: str | None = None,
) -> list[InviteResponse]:
    """List invitations, most recent first. Pass status_filter=pending to narrow."""
    filt = InviteStatus(status_filter) if status_filter in {s.value for s in InviteStatus} else None
    rows = await InvitationsRepository(request.state.db).list_with_inviter(filt)
    return [_invite_to_response(inv, by_name or "") for (inv, by_name) in rows]


@router.post("/invitations", status_code=status.HTTP_201_CREATED)
async def create_invitations(
    body: InviteCreateRequest,
    request: Request,
    admin: User = Depends(require_role("admin")),
) -> dict[str, Any]:
    """Create one or more invitations. Skips existing users and refreshes duplicate pending invites."""
    db: AsyncSession = request.state.db
    created, errors = await InvitationsRepository(db).create_many(
        [NewInvite(email=i.email, name=i.name, role=i.role) for i in body.invites],
        policy=_invite_policy(request),
        invited_by=admin.id,
    )
    if created:
        await _record_audit(
            db, admin.id, "create_invitations", "invitations",
            {"emails": [inv.email for inv in created]},
        )
    await db.commit()
    responses = [_invite_to_response(inv, admin.name) for inv in created]
    return {"created": [r.model_dump() for r in responses], "errors": errors}


@router.post("/invitations/{invite_id}/resend")
async def resend_invitation(
    invite_id: UUID,
    request: Request,
    admin: User = Depends(require_role("admin")),
) -> InviteResponse:
    """Regenerate the token and extend the expiry of a pending invitation."""
    db: AsyncSession = request.state.db
    inv = await InvitationsRepository(db).resend(
        invite_id, policy=_invite_policy(request), invited_by=admin.id
    )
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
    inv = await InvitationsRepository(db).revoke(invite_id)
    await _record_audit(db, admin.id, "revoke_invitation", f"invitations/{invite_id}", {"email": inv.email})
    await db.commit()


@router.get("/invitations/lookup/{token}")
async def lookup_invitation(token: str, request: Request) -> dict[str, Any]:
    """Public: resolve an invite token so the accept page can show who's invited and to what."""
    await check_rate_limit_anon(request)
    inv = await InvitationsRepository(request.state.db).get_by_token(token)
    if inv is None:
        raise InvalidInvitationError()
    valid = invitation_is_valid(inv)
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
    await check_rate_limit_anon(request)
    db: AsyncSession = request.state.db
    inv, user = await InvitationsRepository(db).accept(body.token, name=body.name)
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
    analytics = AnalyticsRepository(request.state.db)
    # Question text across all users is for administrators, unless the
    # installation opts everyone in. The key is absent, not empty, otherwise.
    privacy = request.app.state.settings.privacy
    scope = await read_scope(request.state.db, user, request.app.state.settings)
    show_top = user.role.value == "admin" or privacy.show_top_queries_to_all
    return {
        "period_days": days,
        "total_queries": await analytics.total_queries(days),
        "query_volume": await analytics.query_volume(days),
        **({"top_queries": await analytics.top_queries(days)} if show_top else {}),
        "source_usage": await analytics.source_usage(await scope.readable_source_ids(request.state.db)),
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
    return await get_usage_stats(request, user)


# ---------------------------------------------------------------------------
# Graph — entity/relation/community stats and community rebuild
# ---------------------------------------------------------------------------

@router.get("/graph/stats")
async def graph_stats(
    request: Request,
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Counts across the graph tables — useful for the Sources/Admin panels."""
    db: AsyncSession = request.state.db
    enabled = request.app.state.settings.graph.enabled
    scope = await read_scope(db, user, request.app.state.settings)
    readable = await scope.readable_source_ids(db)
    if readable is not None:
        # Count only what was extracted from sources this user can read.
        # Communities span sources, so they are not attributed to anyone.
        ids = list(readable)
        counts = (await db.execute(
            text(
                "SELECT (SELECT COUNT(*) FROM entities WHERE source_id = ANY(:ids)), "
                "(SELECT COUNT(*) FROM relations WHERE source_id = ANY(:ids) AND valid_to IS NULL), "
                "(SELECT COUNT(*) FROM relations WHERE source_id = ANY(:ids))"
            ),
            {"ids": ids},
        )).one()
        return {
            "enabled": enabled,
            "entities": int(counts[0]),
            "relations_live": int(counts[1]),
            "relations_superseded": int(counts[2]) - int(counts[1]),
            "communities": 0,
        }
    entities = (await db.execute(text("SELECT COUNT(*) FROM entities"))).scalar_one()
    relations_live = (
        await db.execute(text("SELECT COUNT(*) FROM relations WHERE valid_to IS NULL"))
    ).scalar_one()
    relations_total = (await db.execute(text("SELECT COUNT(*) FROM relations"))).scalar_one()
    communities = (await db.execute(text("SELECT COUNT(*) FROM communities"))).scalar_one()
    return {
        "enabled": enabled,
        "entities": int(entities),
        "relations_live": int(relations_live),
        "relations_superseded": int(relations_total) - int(relations_live),
        "communities": int(communities),
    }


# A fixed advisory-lock key for the community rebuild — arbitrary but stable
# so every worker fights over the same key. `pg_try_advisory_lock` returns
# false when another session already holds it, giving us instance-wide
# mutual exclusion without a Redis dep on this path.
_COMMUNITY_REBUILD_LOCK_KEY = 730123001


async def _run_community_rebuild(session_factory: Any, settings: Any, registry: Any) -> None:
    """Background task that owns the rebuild + advisory lock + gauge.

    Runs on its own DB session (the request's session is long gone by the
    time this task fires). Releases the advisory lock in a finally so a
    crash inside the LLM summary loop can't strand the lock.
    """
    from app.graph import CommunityBuilder
    from app.observability import community_rebuild_in_progress

    community_rebuild_in_progress.set(1)
    try:
        async with session_factory() as db:
            builder = CommunityBuilder(
                db,
                distill=registry.get_distill_provider(),
                embed=registry.get_embed_provider(),
                min_size=settings.graph.community_min_size,
            )
            try:
                stats = await builder.rebuild()
                await db.commit()
                logger.info(
                    "community rebuild finished: %d entities, %d relations, "
                    "%d communities, %d skipped-small",
                    stats.entities, stats.relations, stats.communities, stats.skipped_small,
                )
            except Exception:
                await db.rollback()
                logger.exception("community rebuild failed")
            finally:
                # Release the advisory lock via the same session that holds it.
                try:
                    await db.execute(
                        text("SELECT pg_advisory_unlock(:k)"),
                        {"k": _COMMUNITY_REBUILD_LOCK_KEY},
                    )
                    await db.commit()
                except Exception:
                    logger.debug("advisory_unlock failed", exc_info=True)
    finally:
        from app import usage as _usage
        _usage.flush_background(session_factory)
        community_rebuild_in_progress.set(0)


@router.post("/graph/communities/rebuild")
async def rebuild_communities(
    request: Request,
    user=Depends(require_role("admin")),
) -> dict[str, Any]:
    """Detect communities and refresh the communities table.

    Fire-and-forget: the handler tries to grab a Postgres advisory lock and
    kicks the rebuild into a background task, returning ``{status: "started"}``
    immediately. A second concurrent call finds the lock held and returns
    409 without doing any work — no two workers can race the table or the
    distill provider client at the same time.
    """
    settings = request.app.state.settings
    registry = request.app.state.provider_registry
    session_factory = request.app.state.session_factory
    db: AsyncSession = request.state.db

    # Try to grab the lock on the *background* session, not the request's.
    # We open the session inline so we can hand its lock to the task —
    # actually simpler: probe with the request session, then re-acquire in
    # the background task. Advisory locks are session-scoped, so we need to
    # acquire *inside* the task. The probe here is racy but the acquire
    # inside the task is authoritative.
    probe = await db.execute(
        text("SELECT pg_try_advisory_lock(:k)"), {"k": _COMMUNITY_REBUILD_LOCK_KEY}
    )
    got = bool(probe.scalar())
    if not got:
        raise HTTPException(
            status_code=409,
            detail="A community rebuild is already in progress. Try again once it finishes.",
        )
    # Release the probe-side lock; the background task will re-acquire.
    await db.execute(
        text("SELECT pg_advisory_unlock(:k)"), {"k": _COMMUNITY_REBUILD_LOCK_KEY}
    )
    await db.commit()

    async def _guarded():
        async with session_factory() as guard_db:
            got_bg = (await guard_db.execute(
                text("SELECT pg_try_advisory_lock(:k)"),
                {"k": _COMMUNITY_REBUILD_LOCK_KEY},
            )).scalar()
            if not got_bg:
                logger.info("community rebuild: lock unavailable at task start; skipping")
                return
            # Hand off — the task acquires its own session inside.
            try:
                await _run_community_rebuild(session_factory, settings, registry)
            finally:
                try:
                    await guard_db.execute(
                        text("SELECT pg_advisory_unlock(:k)"),
                        {"k": _COMMUNITY_REBUILD_LOCK_KEY},
                    )
                    await guard_db.commit()
                except Exception:
                    logger.debug("guard advisory_unlock failed", exc_info=True)

    asyncio.create_task(_guarded())
    return {"status": "started"}


# ---------------------------------------------------------------------------
# Cost caps — instance-wide daily $ ceiling + analytics dashboard endpoint
# ---------------------------------------------------------------------------

async def _check_instance_cost_cap(request: Request) -> None:
    """Enforce the daily $ ceiling across the whole instance.

    Reads today's total from ``token_usage``. Hard 429 at 100%, warning
    header at ``warn_at_fraction`` (default 80%). No-op when
    ``cost_caps.enabled`` is False.
    """
    cfg = getattr(request.app.state.settings, "cost_caps", None)
    if cfg is None or not cfg.enabled or cfg.daily_usd_ceiling <= 0:
        return
    db: AsyncSession = request.state.db
    result = await db.execute(
        text(
            "SELECT COALESCE(SUM(cost_usd), 0)::float AS spend "
            "FROM token_usage WHERE occurred_at >= date_trunc('day', now())"
        )
    )
    spend = float(result.scalar_one() or 0.0)
    ceiling = float(cfg.daily_usd_ceiling)

    if spend >= ceiling:
        raise HTTPException(
            status_code=429,
            detail=(
                f"Instance daily cost ceiling exceeded (${spend:.2f} / ${ceiling:.2f}). "
                f"Resets at midnight UTC."
            ),
            headers={
                "X-Nexus-Cost-Today": f"{spend:.4f}",
                "X-Nexus-Cost-Ceiling": f"{ceiling:.2f}",
            },
        )


@router.get("/analytics/cost")
async def analytics_cost(
    request: Request,
    days: int = 7,
    user: User = Depends(require_role("admin")),
) -> dict[str, Any]:
    """Admin cost dashboard: today's spend + top users + provider split."""
    db: AsyncSession = request.state.db
    cfg = request.app.state.settings.cost_caps

    today = (await db.execute(text(
        "SELECT COALESCE(SUM(cost_usd), 0)::float "
        "FROM token_usage WHERE occurred_at >= date_trunc('day', now())"
    ))).scalar_one()

    window = (await db.execute(
        text(
            "SELECT COALESCE(SUM(cost_usd), 0)::float "
            "FROM token_usage WHERE occurred_at >= now() - :d * INTERVAL '1 day'"
        ),
        {"d": max(1, min(days, 90))},
    )).scalar_one()

    top_users_rows = (await db.execute(
        text(
            "SELECT COALESCE(u.email, 'deleted') AS email, u.id AS user_id, "
            "       COALESCE(SUM(tu.cost_usd), 0)::float AS cost, "
            "       COALESCE(SUM(tu.input_tokens + tu.output_tokens), 0)::bigint AS tokens "
            "FROM token_usage tu LEFT JOIN users u ON u.id = tu.user_id "
            "WHERE tu.occurred_at >= now() - :d * INTERVAL '1 day' "
            "GROUP BY u.email, u.id ORDER BY cost DESC LIMIT 10"
        ),
        {"d": max(1, min(days, 90))},
    )).all()

    by_provider = (await db.execute(
        text(
            "SELECT provider, "
            "       COALESCE(SUM(cost_usd), 0)::float AS cost, "
            "       COALESCE(SUM(input_tokens + output_tokens), 0)::bigint AS tokens "
            "FROM token_usage WHERE occurred_at >= now() - :d * INTERVAL '1 day' "
            "GROUP BY provider ORDER BY cost DESC"
        ),
        {"d": max(1, min(days, 90))},
    )).all()

    from app.privacy import pseudonymizer
    _who = pseudonymizer(request.app.state.settings)
    return {
        "window_days": days,
        "cost_today_usd": round(float(today), 4),
        "cost_window_usd": round(float(window), 4),
        "daily_ceiling_usd": cfg.daily_usd_ceiling,
        "warn_fraction": cfg.warn_at_fraction,
        "top_users": [
            # "email" holds a pseudonym when identities are hidden.
            {"email": _who.label(r.user_id, r.email) or r.email, "cost_usd": round(r.cost, 4), "tokens": int(r.tokens)}
            for r in top_users_rows
        ],
        "by_provider": [
            {"provider": r.provider, "cost_usd": round(r.cost, 4), "tokens": int(r.tokens)}
            for r in by_provider
        ],
    }


