"""Audit-log repository.

Centralises the four audit-log queries that were previously inline SQL in
``routes.py``: recording an entry, fetching recent queries, listing all rows,
and fetching recent activity for a specific user (notifications).

Methods ``flush`` but never ``commit``; the caller owns the unit of work.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import event, select
from sqlalchemy.orm import Session
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import AuditLog, User


_PENDING = "audit_sink_pending"


def _queue_after_commit(db: AsyncSession, event: dict) -> None:
    db.sync_session.info.setdefault(_PENDING, []).append(event)


@event.listens_for(Session, "after_commit")
def _send_committed(session: Session) -> None:
    from app import audit_sink

    for pending in session.info.pop(_PENDING, []):
        audit_sink.emit(pending)


@event.listens_for(Session, "after_rollback")
def _forget_rolled_back(session: Session) -> None:
    session.info.pop(_PENDING, None)


class AuditRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    # --- writes ---------------------------------------------------------------

    async def record(
        self,
        user_id: UUID | None,
        action: str,
        resource: str,
        details: dict | None = None,
        ip_address: str | None = None,
    ) -> AuditLog:
        """Append an entry to the audit chain and flush (but never commit).

        The entry is also queued for the export sink, and sent only if the
        caller's transaction commits.
        """
        from app import audit_chain, audit_sink

        entry = await audit_chain.append(
            self._db, user_id=user_id, action=action, resource=resource,
            details=details, ip_address=ip_address,
        )
        if audit_sink.current().enabled:
            _queue_after_commit(self._db, {
                "ts": entry.created_at.isoformat(), "seq": entry.seq, "action": action,
                "actor": audit_sink.actor(user_id), "resource": resource,
                "details": entry.details or {}, "entry_hash": entry.entry_hash,
            })
        return entry

    # --- reads ----------------------------------------------------------------

    async def recent_queries(self, limit: int = 10, *, user_id: UUID | None = None) -> list[AuditLog]:
        """Audit rows where ``action='query'``, newest first.

        ``user_id`` restricts the result to that user's own questions; ``None``
        returns everyone's and is for administrators only.
        """
        stmt = select(AuditLog).where(AuditLog.action == "query")
        if user_id is not None:
            stmt = stmt.where(AuditLog.user_id == user_id)
        result = await self._db.execute(stmt.order_by(AuditLog.created_at.desc()).limit(limit))
        return list(result.scalars().all())

    async def list_all(
        self, limit: int = 50, offset: int = 0
    ) -> list[tuple[AuditLog, str | None]]:
        """All audit rows with the actor's e-mail (None once erased), newest first."""
        result = await self._db.execute(
            select(AuditLog, User.email)
            .outerjoin(User, User.id == AuditLog.user_id)
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return [(row[0], row[1]) for row in result.all()]

    async def recent_for_user(
        self,
        user_id: UUID,
        *,
        exclude_action: str = "query",
        limit: int = 10,
    ) -> list[AuditLog]:
        """Recent audit rows for *user_id*, excluding one action type."""
        result = await self._db.execute(
            select(AuditLog)
            .where(AuditLog.user_id == user_id, AuditLog.action != exclude_action)
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())
