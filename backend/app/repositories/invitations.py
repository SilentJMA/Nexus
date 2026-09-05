"""Invitations repository.

The richest slice so far: a deep module over the ``invitations`` aggregate that
owns the invite lifecycle -- issuing with a TTL and an optional email-domain
allow-list, de-duplicating and refreshing pending invites, regenerating tokens
on resend, revoking, and accepting (validating the token and provisioning the
user). Token generation and the clock live inside the module.

The policy inputs the web layer reads from config (``ttl_days``,
``allowed_domains``) are passed in as an ``InvitePolicy`` so the repository stays
decoupled from app settings and is trivially testable with any policy.

Methods ``flush`` but never ``commit``; the caller owns the unit of work.
"""

from __future__ import annotations

import secrets
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import Invitation, InviteStatus, User, UserRole
from app.repositories.errors import (
    InvalidInvitationError,
    InvitationAlreadyAcceptedError,
    InvitationExpiredError,
    InvitationInactiveError,
    InvitationNotFoundError,
)


@dataclass(frozen=True)
class InvitePolicy:
    """Instance rules for issuing invites, read from config by the web layer."""

    ttl_days: int
    allowed_domains: frozenset[str] = frozenset()  # empty means allow any domain


@dataclass(frozen=True)
class NewInvite:
    """One requested invite, decoupled from the API request model."""

    email: str
    name: str = ""
    role: str = "member"


def invitation_is_valid(inv: Invitation, now: datetime | None = None) -> bool:
    """A single home for 'pending and not past its expiry'."""
    now = now or datetime.now(timezone.utc)
    return inv.status == InviteStatus.pending and (
        inv.expires_at is None or inv.expires_at > now
    )


def _new_token() -> str:
    return secrets.token_urlsafe(32)


class InvitationsRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    # --- reads -------------------------------------------------------------

    async def list_with_inviter(
        self, status_filter: InviteStatus | None = None
    ) -> list[tuple[Invitation, str | None]]:
        """Invitations newest-first, each paired with the inviter's name."""
        stmt = (
            select(Invitation, User.name)
            .outerjoin(User, User.id == Invitation.invited_by)
            .order_by(Invitation.created_at.desc())
        )
        if status_filter is not None:
            stmt = stmt.where(Invitation.status == status_filter)
        result = await self._db.execute(stmt)
        return [(inv, name) for (inv, name) in result.all()]

    async def get(self, invite_id: UUID) -> Invitation | None:
        result = await self._db.execute(
            select(Invitation).where(Invitation.id == invite_id)
        )
        return result.scalar_one_or_none()

    async def get_by_token(self, token: str) -> Invitation | None:
        result = await self._db.execute(
            select(Invitation).where(Invitation.token == token)
        )
        return result.scalar_one_or_none()

    # --- issue -------------------------------------------------------------

    async def _email_is_member(self, email: str) -> bool:
        result = await self._db.execute(
            select(User.id).where(func.lower(User.email) == email)
        )
        return result.scalar_one_or_none() is not None

    async def _pending_for(self, email: str) -> Invitation | None:
        result = await self._db.execute(
            select(Invitation).where(
                func.lower(Invitation.email) == email,
                Invitation.status == InviteStatus.pending,
            )
        )
        return result.scalar_one_or_none()

    async def create_many(
        self,
        items: Sequence[NewInvite],
        *,
        policy: InvitePolicy,
        invited_by: UUID,
    ) -> tuple[list[Invitation], list[dict[str, str]]]:
        """Issue a batch. Returns (created, errors).

        Skips existing members, de-duplicates within the batch, enforces the
        domain allow-list, and refreshes an outstanding pending invite for the
        same email instead of duplicating it.
        """
        now = datetime.now(timezone.utc)
        expires = now + timedelta(days=policy.ttl_days)
        created: list[Invitation] = []
        errors: list[dict[str, str]] = []
        seen: set[str] = set()

        for item in items:
            email = item.email.strip().lower()
            if not email or "@" not in email:
                errors.append({"email": item.email, "detail": "Invalid email address"})
                continue
            if policy.allowed_domains and email.rsplit("@", 1)[-1] not in policy.allowed_domains:
                errors.append({"email": email, "detail": "Email domain is not on the allowed list"})
                continue
            if email in seen:
                continue
            seen.add(email)

            if await self._email_is_member(email):
                errors.append({"email": email, "detail": "Already a member"})
                continue

            inv = await self._pending_for(email)
            if inv is not None:
                inv.name = item.name.strip() or inv.name
                inv.role = UserRole(item.role)
                inv.token = _new_token()
                inv.invited_by = invited_by
                inv.expires_at = expires
            else:
                inv = Invitation(
                    email=email,
                    name=item.name.strip(),
                    role=UserRole(item.role),
                    token=_new_token(),
                    status=InviteStatus.pending,
                    invited_by=invited_by,
                    expires_at=expires,
                )
                self._db.add(inv)
            await self._db.flush()
            created.append(inv)

        return created, errors

    async def resend(
        self, invite_id: UUID, *, policy: InvitePolicy, invited_by: UUID
    ) -> Invitation:
        """Regenerate the token and extend the expiry of a pending invitation."""
        inv = await self.get(invite_id)
        if inv is None:
            raise InvitationNotFoundError()
        if inv.status == InviteStatus.accepted:
            raise InvitationAlreadyAcceptedError()
        inv.token = _new_token()
        inv.status = InviteStatus.pending
        inv.expires_at = datetime.now(timezone.utc) + timedelta(days=policy.ttl_days)
        inv.invited_by = invited_by
        await self._db.flush()
        return inv

    async def revoke(self, invite_id: UUID) -> Invitation:
        inv = await self.get(invite_id)
        if inv is None:
            raise InvitationNotFoundError()
        inv.status = InviteStatus.revoked
        await self._db.flush()
        return inv

    # --- accept (public) ---------------------------------------------------

    async def accept(self, token: str, *, name: str = "") -> tuple[Invitation, User]:
        """Accept an invite, provisioning (or reusing) the user it was for.

        Raises ``InvalidInvitationError`` (unknown token),
        ``InvitationInactiveError`` (not pending), or ``InvitationExpiredError``.
        """
        inv = await self.get_by_token(token)
        if inv is None:
            raise InvalidInvitationError()
        now = datetime.now(timezone.utc)
        if inv.status != InviteStatus.pending:
            raise InvitationInactiveError()
        if inv.expires_at is not None and inv.expires_at <= now:
            raise InvitationExpiredError()

        existing = await self._db.execute(
            select(User).where(func.lower(User.email) == inv.email)
        )
        user = existing.scalar_one_or_none()
        if user is None:
            user = User(
                email=inv.email,
                name=(name.strip() or inv.name or inv.email.split("@")[0]),
                role=inv.role,
            )
            self._db.add(user)
            await self._db.flush()

        inv.status = InviteStatus.accepted
        inv.accepted_at = now
        inv.accepted_user_id = user.id
        await self._db.flush()
        return inv, user
