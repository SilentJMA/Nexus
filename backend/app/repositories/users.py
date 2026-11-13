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

import hashlib
from dataclasses import dataclass, field
from typing import Any
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import (
    ApiKey,
    AuditLog,
    Conversation,
    GuardrailEvent,
    Invitation,
    PolicyAcceptance,
    ProjectMember,
    QueryEvaluation,
    TokenUsage,
    User,
    UserRole,
    UserSession,
)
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


# Keys removed from an erased user's audit entries: free text they typed, and
# anything that names a person. Action, resource and time are kept.
AUDIT_FREE_TEXT_KEYS = ("query", "question", "comment", "email", "name")


def user_pseudonym(user_id: UUID) -> str:
    """A stable stand-in for a user id in records that outlive the user."""
    return hashlib.sha256(str(user_id).encode()).hexdigest()[:12]


@dataclass(frozen=True)
class ErasureReceipt:
    """What an erasure removed. Carries counts and a pseudonym, never identity."""

    pseudonym: str
    counts: dict[str, int] = field(default_factory=dict)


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

    async def erase(
        self, user_id: UUID, *, acting_user_id: UUID | None, system: bool = False, settings: Any = None,
    ) -> ErasureReceipt:
        """Erase a user: delete what they wrote, anonymise what must be kept.

        Deleted: conversations and messages, answer evaluations and guardrail
        events (both hold question text), API keys, memberships, invitations
        they sent or accepted. Anonymised: their audit entries (actor cleared,
        free text and address removed) and other people's audit entries about
        them (e-mail removed). Kept without an owner: token usage (numbers
        only) and the projects they created.

        Raises ``SelfDeleteError`` if a user targets their own account,
        ``UserNotFoundError`` if absent (so a repeat request is a 404),
        ``LastAdminError`` if this would remove the final admin.
        """
        if user_id == acting_user_id and not system:
            raise SelfDeleteError("You cannot delete your own account")

        target = await self.get(user_id)
        if target is None:
            raise UserNotFoundError()
        # ``system`` is the re-application of an erasure that already happened
        # (after a backup restore): the guards were passed the first time.
        if not system and target.role == UserRole.admin and await self.count_admins() <= 1:
            raise LastAdminError("Cannot delete the last remaining admin")

        db = self._db
        email = target.email.strip().lower()
        counts: dict[str, int] = {}

        async def run(label: str, statement) -> None:
            counts[label] = int((await db.execute(statement)).rowcount or 0)

        own_conversations = select(Conversation.id).where(Conversation.user_id == user_id)
        own_evaluations = select(QueryEvaluation.id).where(
            or_(
                QueryEvaluation.user_id == user_id,
                QueryEvaluation.conversation_id.in_(own_conversations),
            )
        )
        await run("guardrail_events", delete(GuardrailEvent).where(
            or_(GuardrailEvent.user_id == user_id, GuardrailEvent.evaluation_id.in_(own_evaluations))
        ))
        await run("query_evaluations", delete(QueryEvaluation).where(
            or_(
                QueryEvaluation.user_id == user_id,
                QueryEvaluation.conversation_id.in_(own_conversations),
            )
        ))
        # Messages go with their conversation (ON DELETE CASCADE).
        await run("conversations", delete(Conversation).where(Conversation.user_id == user_id))
        await run("token_usage_unlinked", update(TokenUsage).where(
            TokenUsage.user_id == user_id).values(user_id=None))
        from app.models.schema import UserMemory
        await run("user_memories", delete(UserMemory).where(UserMemory.user_id == user_id))
        await run("api_keys", delete(ApiKey).where(ApiKey.user_id == user_id))
        await run("project_members", delete(ProjectMember).where(ProjectMember.user_id == user_id))
        await run("sessions", delete(UserSession).where(UserSession.user_id == user_id))
        await run("policy_acceptances", delete(PolicyAcceptance).where(PolicyAcceptance.user_id == user_id))
        # Invitations they sent hold other people's addresses on their behalf;
        # the one they accepted holds their own.
        await run("invitations", delete(Invitation).where(
            or_(
                Invitation.invited_by == user_id,
                Invitation.accepted_user_id == user_id,
                func.lower(Invitation.email) == email,
            )
        ))

        strip_keys = " ".join(f"- '{k}'" for k in AUDIT_FREE_TEXT_KEYS)
        # Their own entries: no actor, no free text, no address.
        counts["audit_anonymised"] = int((await db.execute(
            text(
                f"UPDATE audit_log SET user_id = NULL, ip_address = NULL, redacted_at = now(), "
                f"details = COALESCE(details, '{{}}'::jsonb) {strip_keys} "
                "WHERE user_id = :uid"
            ),
            {"uid": user_id},
        )).rowcount or 0)
        # Entries other people made about them: drop the identifying details.
        counts["audit_about_user"] = int((await db.execute(
            text(
                "UPDATE audit_log SET details = details - 'email' - 'name', redacted_at = now() "
                "WHERE resource = :res OR lower(details->>'email') = :email"
            ),
            {"res": f"users/{user_id}", "email": email},
        )).rowcount or 0)

        await db.execute(delete(User).where(User.id == user_id))
        # Remembered (by id only) so that restoring an older backup erases them again.
        from app import erasure_ledger
        await erasure_ledger.record(
            db, user_id, user_pseudonym(acting_user_id) if acting_user_id else "system", settings,
        )
        await db.flush()
        return ErasureReceipt(pseudonym=user_pseudonym(user_id), counts=counts)
