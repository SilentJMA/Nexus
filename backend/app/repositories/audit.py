"""Audit-log repository.

Centralises the four audit-log queries that were previously inline SQL in
``routes.py``: recording an entry, fetching recent queries, listing all rows,
and fetching recent activity for a specific user (notifications).

Methods ``flush`` but never ``commit``; the caller owns the unit of work.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import AuditLog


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
        """Create an audit-log entry and flush (but never commit)."""
        entry = AuditLog(
            user_id=user_id,
            action=action,
            resource=resource,
            details=details or {},
            ip_address=ip_address,
        )
        self._db.add(entry)
        await self._db.flush()
        return entry

    # --- reads ----------------------------------------------------------------

    async def recent_queries(self, limit: int = 10) -> list[AuditLog]:
        """Audit rows where ``action='query'``, newest first."""
        result = await self._db.execute(
            select(AuditLog)
            .where(AuditLog.action == "query")
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_all(
        self, limit: int = 50, offset: int = 0
    ) -> list[AuditLog]:
        """All audit rows, newest first, with pagination."""
        result = await self._db.execute(
            select(AuditLog)
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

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
