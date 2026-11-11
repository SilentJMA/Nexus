"""API keys repository.

User-scoped CRUD for API keys. Every operation filters by ``user_id`` so a key
owned by another user is indistinguishable from one that does not exist.

Methods ``flush`` but never ``commit``; the caller owns the unit of work.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import ApiKey
from app.repositories.errors import ApiKeyNotFoundError


class ApiKeysRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def list_for_user(self, user_id: UUID) -> list[ApiKey]:
        """Return all API keys for *user_id*, newest first."""
        result = await self._db.execute(
            select(ApiKey)
            .where(ApiKey.user_id == user_id)
            .order_by(ApiKey.created_at.desc())
        )
        return list(result.scalars().all())

    async def create(
        self,
        user_id: UUID,
        name: str,
        key_hash: str,
        key_prefix: str,
        project_id: UUID | None = None,
        expires_at: datetime | None = None,
    ) -> ApiKey:
        """Create and flush a new API key. ``expires_at`` None = no expiry."""
        api_key = ApiKey(
            user_id=user_id,
            name=name,
            key_hash=key_hash,
            key_prefix=key_prefix,
            project_id=project_id,
            expires_at=expires_at,
        )
        self._db.add(api_key)
        await self._db.flush()
        return api_key

    async def delete(self, key_id: UUID, user_id: UUID) -> ApiKey:
        """Delete a user-scoped API key, raising if not found."""
        result = await self._db.execute(
            select(ApiKey).where(ApiKey.id == key_id, ApiKey.user_id == user_id)
        )
        api_key = result.scalar_one_or_none()
        if api_key is None:
            raise ApiKeyNotFoundError()
        await self._db.delete(api_key)
        await self._db.flush()
        return api_key


def key_lifetime_days(requested: int | None, max_age_days: int) -> int | None:
    """How long a new key lives: the shorter of the request and the policy.

    ``None`` means it does not expire, which is only possible when the
    installation sets no maximum and the creator asks for none.
    """
    requested = requested if requested and requested > 0 else None
    if max_age_days > 0:
        return min(requested, max_age_days) if requested else max_age_days
    return requested
