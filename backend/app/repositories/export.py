"""Data-subject export: everything the system holds about one user.

Interface: ``await UserExport(db).build(user_id) -> dict | None`` (None when
the user does not exist, e.g. after erasure). The document is plain JSON with
a ``schema_version``; API-key hashes and session tokens are never included.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import (
    ApiKey,
    AuditLog,
    Conversation,
    ConversationMessage,
    GuardrailEvent,
    Invitation,
    PolicyAcceptance,
    Project,
    ProjectMember,
    QueryEvaluation,
    TokenUsage,
    User,
    UserMemory,
    UserSession,
)

SCHEMA_VERSION = 1


def _ts(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _val(value: Any) -> Any:
    return getattr(value, "value", value)


class UserExport:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def _all(self, stmt) -> list[Any]:
        return list((await self._db.execute(stmt)).scalars().all())

    async def build(self, user_id: UUID) -> dict[str, Any] | None:
        user = (await self._db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        if user is None:
            return None

        conversations = await self._all(
            select(Conversation).where(Conversation.user_id == user_id).order_by(Conversation.created_at)
        )
        messages: dict[UUID, list[dict[str, Any]]] = {}
        if conversations:
            for m in await self._all(
                select(ConversationMessage)
                .where(ConversationMessage.conversation_id.in_([c.id for c in conversations]))
                .order_by(ConversationMessage.created_at)
            ):
                messages.setdefault(m.conversation_id, []).append({
                    "role": m.role, "content": m.content, "citations": m.citations or [],
                    "created_at": _ts(m.created_at),
                })

        memberships = (await self._db.execute(
            select(ProjectMember, Project.name)
            .join(Project, Project.id == ProjectMember.project_id)
            .where(ProjectMember.user_id == user_id)
        )).all()

        return {
            "schema_version": SCHEMA_VERSION,
            "profile": {
                "id": str(user.id), "email": user.email, "name": user.name, "role": _val(user.role),
                "created_at": _ts(user.created_at), "preferences": user.preferences or {},
            },
            "api_keys": [
                {
                    "name": k.name, "prefix": k.key_prefix, "created_at": _ts(k.created_at),
                    "last_used_at": _ts(k.last_used_at), "expires_at": _ts(getattr(k, "expires_at", None)),
                }
                for k in await self._all(select(ApiKey).where(ApiKey.user_id == user_id))
            ],
            "project_memberships": [
                {"project_id": str(m.project_id), "project": name, "role": _val(m.role)}
                for m, name in memberships
            ],
            "conversations": [
                {
                    "id": str(c.id), "title": c.title, "project_ids": c.project_ids or [],
                    "created_at": _ts(c.created_at), "updated_at": _ts(c.updated_at),
                    "messages": messages.get(c.id, []),
                }
                for c in conversations
            ],
            "evaluations": [
                {
                    "created_at": _ts(e.created_at), "query": e.query, "answer": e.answer,
                    "overall": e.overall, "groundedness": e.groundedness, "relevance": e.relevance,
                    "citation_coverage": e.citation_coverage, "citation_validity": e.citation_validity,
                    "flags": e.flags or [], "abstained": e.abstained,
                    "rating": e.feedback, "comment": e.feedback_comment, "rated_at": _ts(e.feedback_at),
                }
                for e in await self._all(
                    select(QueryEvaluation).where(QueryEvaluation.user_id == user_id)
                    .order_by(QueryEvaluation.created_at)
                )
            ],
            "guardrail_events": [
                {
                    "created_at": _ts(g.created_at), "stage": g.stage, "rule": g.rule, "action": g.action,
                    "detail": g.detail, "query_preview": g.query_preview,
                }
                for g in await self._all(
                    select(GuardrailEvent).where(GuardrailEvent.user_id == user_id)
                    .order_by(GuardrailEvent.created_at)
                )
            ],
            "audit_entries": [
                {
                    "created_at": _ts(a.created_at), "action": a.action, "resource": a.resource,
                    "details": a.details or {}, "ip_address": a.ip_address,
                }
                for a in await self._all(
                    select(AuditLog).where(AuditLog.user_id == user_id).order_by(AuditLog.created_at)
                )
            ],
            "token_usage": [
                {
                    "occurred_at": _ts(t.occurred_at), "provider": t.provider, "model": t.model,
                    "input_tokens": t.input_tokens, "output_tokens": t.output_tokens,
                    "cost_usd": float(t.cost_usd or 0),
                }
                for t in await self._all(
                    select(TokenUsage).where(TokenUsage.user_id == user_id).order_by(TokenUsage.occurred_at)
                )
            ],
            "invitations_sent": [
                {
                    "email": i.email, "role": _val(i.role), "status": _val(i.status),
                    "created_at": _ts(i.created_at), "accepted_at": _ts(i.accepted_at),
                }
                for i in await self._all(select(Invitation).where(Invitation.invited_by == user_id))
            ],
            "memory_notes": [
                {"content": m.content, "created_at": _ts(m.created_at)}
                for m in await self._all(
                    select(UserMemory).where(UserMemory.user_id == user_id).order_by(UserMemory.created_at)
                )
            ],
            "policy_acceptances": [
                {"policy_version": p.policy_version, "accepted_at": _ts(p.accepted_at)}
                for p in await self._all(select(PolicyAcceptance).where(PolicyAcceptance.user_id == user_id))
            ],
            "sessions": [
                {
                    "created_at": _ts(s.created_at), "last_seen_at": _ts(s.last_seen_at),
                    "expires_at": _ts(s.expires_at), "ip": s.ip, "user_agent": s.user_agent,
                }
                for s in await self._all(select(UserSession).where(UserSession.user_id == user_id))
            ],
        }
