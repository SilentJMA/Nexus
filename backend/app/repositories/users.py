"""Users repository.

A deep module over the ``users`` aggregate: the SQL and the domain invariants
(last-admin protection, self-delete guard, unique email) live behind a small
interface. Handlers construct ``UsersRepository(request.state.db)`` and call one
method; tests construct it with a test session and call the same method.

Transaction ownership stays with the caller: these methods ``flush`` but never
``commit``, so the request (or the test) controls the unit of work. Cross-cutting
audit logging stays in the API adapter, which knows the acting user and request.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import ApiKey, Invitation, ProjectMember, User, UserRole
from app.repositories.errors import (
    EmailExistsError,
    LastAdminError,
    SelfDeleteError,
    UserNotFoundError,
)


@dataclass(frozen=True)
class UserWithStats:
    """A user plus the API-key statistics the members table displays."""

    user: User
    api_key_count: int
    last_active_at: datetime | None


class UsersRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    # --- reads -------------------------------------------------------------

    async def list_with_stats(self) -> list[UserWithStats]:
        """All users, oldest first, each with API-key count and last activity."""
        key_count = func.count(ApiKey.id)
        last_used = func.max(ApiKey.last_used_at)
        result = await self._db.execute(
            select(User, key_count, last_used)
            .outerjoin(ApiKey, ApiKey.user_id == User.id)
            .group_by(User.id)
            .order_by(User.created_at.asc())
        )
        return [
            UserWithStats(user=u, api_key_count=int(cnt or 0), last_active_at=last)
            for (u, cnt, last) in result.all()
        ]

    async def get(self, user_id: UUID) -> User | None:
        result = await self._db.execute(select(User).where(User.id == user_id))
        return result.scalar_one_or_none()

    async def stats_for(self, user_id: UUID) -> tuple[int, datetime | None]:
        result = await self._db.execute(
            select(func.count(ApiKey.id), func.max(ApiKey.last_used_at)).where(
                ApiKey.user_id == user_id
            )
        )
        cnt, last = result.one()
        return int(cnt or 0), last

    async def count_admins(self) -> int:
        result = await self._db.execute(
            select(func.count()).select_from(User).where(User.role == UserRole.admin)
        )
        return int(result.scalar_one())

    # --- mutations (invariant-bearing) -------------------------------------

    async def create(self, *, email: str, name: str, role: str) -> User:
        """Create a user. Raises ``EmailExistsError`` on a duplicate email."""
        normalized = email.strip().lower()
        existing = await self._db.execute(
            select(User).where(func.lower(User.email) == normalized)
        )
        if existing.scalar_one_or_none() is not None:
            raise EmailExistsError()

        user = User(email=normalized, name=name.strip(), role=UserRole(role))
        self._db.add(user)
        await self._db.flush()
        await self._db.refresh(user)
        return user

    async def update(
        self,
        user_id: UUID,
        *,
        name: str | None = None,
        role: str | None = None,
        rate_limit_override: int | None = None,
        token_budget_override: int | None = None,
        clear_rate_limit_override: bool = False,
        clear_token_budget_override: bool = False,
    ) -> User:
        """Update a user's name / role / rate-limit overrides.

        Nullable override columns are set when a positive int is passed, or
        cleared to NULL when the corresponding ``clear_*`` flag is true.
        Passing neither leaves the stored value untouched.

        Raises ``UserNotFoundError`` if absent, ``LastAdminError`` if this
        would demote the final admin.
        """
        target = await self.get(user_id)
        if target is None:
            raise UserNotFoundError()

        demoting_admin = (
            role is not None and target.role == UserRole.admin and role != "admin"
        )
        if demoting_admin and await self.count_admins() <= 1:
            raise LastAdminError("Cannot remove the last remaining admin")

        values: dict[str, object | None] = {}
        if name is not None:
            values["name"] = name.strip()
        if role is not None:
            values["role"] = UserRole(role)
        if rate_limit_override is not None:
            values["rate_limit_override"] = int(rate_limit_override)
        elif clear_rate_limit_override:
            values["rate_limit_override"] = None
        if token_budget_override is not None:
            values["token_budget_override"] = int(token_budget_override)
        elif clear_token_budget_override:
            values["token_budget_override"] = None
        if values:
            await self._db.execute(
                update(User).where(User.id == user_id).values(**values)
            )
            await self._db.flush()
            await self._db.refresh(target)
        return target

    async def delete(self, user_id: UUID, *, acting_user_id: UUID) -> User:
        """Delete a user and clear the rows that reference them.

        Raises ``SelfDeleteError`` if a user targets their own account,
        ``UserNotFoundError`` if absent, ``LastAdminError`` if this would remove
        the final admin. Returns the deleted user so the caller can audit it.
        """
        if user_id == acting_user_id:
            raise SelfDeleteError("You cannot delete your own account")

        target = await self.get(user_id)
        if target is None:
            raise UserNotFoundError()
        if target.role == UserRole.admin and await self.count_admins() <= 1:
            raise LastAdminError("Cannot delete the last remaining admin")

        await self._db.execute(delete(ApiKey).where(ApiKey.user_id == user_id))
        await self._db.execute(
            delete(ProjectMember).where(ProjectMember.user_id == user_id)
        )
        # Clear invitation references so the FKs (invited_by / accepted_user_id)
        # don't block deletion.
        await self._db.execute(
            delete(Invitation).where(Invitation.invited_by == user_id)
        )
        await self._db.execute(
            update(Invitation)
            .where(Invitation.accepted_user_id == user_id)
            .values(accepted_user_id=None)
        )
        await self._db.execute(delete(User).where(User.id == user_id))
        await self._db.flush()
        return target
