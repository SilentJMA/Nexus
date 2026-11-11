"""Policy-acceptance repository: who has accepted which policy version.

Methods ``flush`` but never ``commit``; the caller owns the unit of work.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import PolicyAcceptance, User


class PolicyRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def has_accepted(self, user_id: UUID, version: str) -> bool:
        row = await self._db.execute(
            select(PolicyAcceptance.user_id).where(
                PolicyAcceptance.user_id == user_id, PolicyAcceptance.policy_version == version,
            )
        )
        return row.first() is not None

    async def accept(self, user_id: UUID, version: str) -> bool:
        """Record acceptance. Returns False when it was already recorded."""
        result = await self._db.execute(
            insert(PolicyAcceptance)
            .values(user_id=user_id, policy_version=version)
            .on_conflict_do_nothing()
        )
        await self._db.flush()
        return bool(result.rowcount)

    async def for_user(self, user_id: UUID) -> list[dict[str, Any]]:
        rows = await self._db.execute(
            select(PolicyAcceptance).where(PolicyAcceptance.user_id == user_id)
            .order_by(PolicyAcceptance.accepted_at)
        )
        return [
            {"policy_version": r.policy_version, "accepted_at": r.accepted_at.isoformat()}
            for r in rows.scalars().all()
        ]

    async def coverage(self, version: str) -> dict[str, Any]:
        """Every user and whether they have accepted ``version``."""
        rows = (await self._db.execute(
            select(User.id, User.email, User.name, User.role, PolicyAcceptance.accepted_at)
            .outerjoin(
                PolicyAcceptance,
                (PolicyAcceptance.user_id == User.id) & (PolicyAcceptance.policy_version == version),
            )
            .order_by(User.email)
        )).all()
        accepted = sum(1 for r in rows if r.accepted_at is not None)
        return {
            "policy_version": version,
            "total_users": len(rows),
            "accepted_users": accepted,
            "percent_accepted": round(100 * accepted / len(rows), 1) if rows else 0.0,
            "users": [
                {
                    "id": str(r.id), "email": r.email, "name": r.name,
                    "role": r.role.value if hasattr(r.role, "value") else str(r.role),
                    "accepted_at": r.accepted_at.isoformat() if r.accepted_at else None,
                }
                for r in rows
            ],
        }

    async def counts(self, version: str) -> tuple[int, int]:
        """(users who accepted ``version``, all users) — no identities."""
        total = (await self._db.execute(select(func.count()).select_from(User))).scalar_one()
        accepted = (await self._db.execute(
            text("SELECT count(*) FROM policy_acceptances WHERE policy_version = :v"), {"v": version}
        )).scalar_one()
        return int(accepted), int(total)
