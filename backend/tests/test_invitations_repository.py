"""Unit tests for the Invitations repository.

Exercise the invite lifecycle -- issue (TTL, domain allow-list, dedupe,
refresh), resend, revoke, and accept (token validation + user provisioning) --
directly through ``InvitationsRepository``. No FastAPI, no HTTP. Each test runs
in the function-scoped ``db`` session and is rolled back on teardown.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import Invitation, InviteStatus, User, UserRole
from app.repositories.errors import (
    InvalidInvitationError,
    InvitationAlreadyAcceptedError,
    InvitationExpiredError,
    InvitationInactiveError,
    InvitationNotFoundError,
)
from app.repositories.invitations import (
    InvitationsRepository,
    InvitePolicy,
    NewInvite,
    invitation_is_valid,
)

_OPEN = InvitePolicy(ttl_days=7)  # allow any domain


async def _clean(db: AsyncSession) -> None:
    for tbl in ("api_keys", "invitations", "project_members", "users"):
        await db.execute(text(f"DELETE FROM {tbl}"))
    await db.flush()


async def _admin(db: AsyncSession) -> User:
    u = User(email=f"admin-{uuid.uuid4().hex}@ex.com", name="Admin", role=UserRole.admin)
    db.add(u)
    await db.flush()
    return u


# --- issue -----------------------------------------------------------------


async def test_create_issues_pending_invite(db: AsyncSession) -> None:
    await _clean(db)
    admin = await _admin(db)
    repo = InvitationsRepository(db)

    created, errors = await repo.create_many(
        [NewInvite(email="New@Example.com", name="  New  ", role="member")],
        policy=_OPEN,
        invited_by=admin.id,
    )
    assert errors == []
    assert len(created) == 1
    inv = created[0]
    assert inv.email == "new@example.com"
    assert inv.name == "New"
    assert inv.status == InviteStatus.pending
    assert inv.token
    assert inv.expires_at is not None and inv.expires_at > datetime.now(timezone.utc)


async def test_invalid_email_is_reported(db: AsyncSession) -> None:
    await _clean(db)
    admin = await _admin(db)
    created, errors = await InvitationsRepository(db).create_many(
        [NewInvite(email="not-an-email")], policy=_OPEN, invited_by=admin.id
    )
    assert created == []
    assert errors == [{"email": "not-an-email", "detail": "Invalid email address"}]


async def test_domain_allow_list_enforced(db: AsyncSession) -> None:
    await _clean(db)
    admin = await _admin(db)
    policy = InvitePolicy(ttl_days=7, allowed_domains=frozenset({"corp.com"}))
    created, errors = await InvitationsRepository(db).create_many(
        [NewInvite(email="ok@corp.com"), NewInvite(email="no@other.com")],
        policy=policy,
        invited_by=admin.id,
    )
    assert [c.email for c in created] == ["ok@corp.com"]
    assert errors == [{"email": "no@other.com", "detail": "Email domain is not on the allowed list"}]


async def test_batch_dedupes_same_email(db: AsyncSession) -> None:
    await _clean(db)
    admin = await _admin(db)
    created, _ = await InvitationsRepository(db).create_many(
        [NewInvite(email="dup@ex.com"), NewInvite(email="DUP@ex.com")],
        policy=_OPEN,
        invited_by=admin.id,
    )
    assert len(created) == 1


async def test_existing_member_is_skipped(db: AsyncSession) -> None:
    await _clean(db)
    admin = await _admin(db)
    db.add(User(email="member@ex.com", name="M", role=UserRole.member))
    await db.flush()
    created, errors = await InvitationsRepository(db).create_many(
        [NewInvite(email="member@ex.com")], policy=_OPEN, invited_by=admin.id
    )
    assert created == []
    assert errors == [{"email": "member@ex.com", "detail": "Already a member"}]


async def test_pending_invite_is_refreshed_not_duplicated(db: AsyncSession) -> None:
    await _clean(db)
    admin = await _admin(db)
    repo = InvitationsRepository(db)
    first, _ = await repo.create_many([NewInvite(email="again@ex.com", role="member")], policy=_OPEN, invited_by=admin.id)
    original_token = first[0].token

    second, _ = await repo.create_many([NewInvite(email="again@ex.com", role="viewer")], policy=_OPEN, invited_by=admin.id)
    assert second[0].id == first[0].id  # same row refreshed
    assert second[0].token != original_token
    assert second[0].role == UserRole.viewer

    total = await db.execute(select(func.count(Invitation.id)).where(Invitation.email == "again@ex.com"))
    assert total.scalar_one() == 1


# --- resend / revoke -------------------------------------------------------


async def test_resend_regenerates_token(db: AsyncSession) -> None:
    await _clean(db)
    admin = await _admin(db)
    repo = InvitationsRepository(db)
    created, _ = await repo.create_many([NewInvite(email="r@ex.com")], policy=_OPEN, invited_by=admin.id)
    old_token = created[0].token

    refreshed = await repo.resend(created[0].id, policy=_OPEN, invited_by=admin.id)
    assert refreshed.token != old_token
    assert refreshed.status == InviteStatus.pending


async def test_resend_missing_and_accepted(db: AsyncSession) -> None:
    await _clean(db)
    admin = await _admin(db)
    repo = InvitationsRepository(db)
    with pytest.raises(InvitationNotFoundError):
        await repo.resend(uuid.uuid4(), policy=_OPEN, invited_by=admin.id)

    inv = Invitation(email="a@ex.com", name="A", role=UserRole.member, token="t-" + uuid.uuid4().hex,
                     status=InviteStatus.accepted, invited_by=admin.id)
    db.add(inv)
    await db.flush()
    with pytest.raises(InvitationAlreadyAcceptedError):
        await repo.resend(inv.id, policy=_OPEN, invited_by=admin.id)


async def test_revoke(db: AsyncSession) -> None:
    await _clean(db)
    admin = await _admin(db)
    repo = InvitationsRepository(db)
    created, _ = await repo.create_many([NewInvite(email="v@ex.com")], policy=_OPEN, invited_by=admin.id)

    revoked = await repo.revoke(created[0].id)
    assert revoked.status == InviteStatus.revoked
    with pytest.raises(InvitationNotFoundError):
        await repo.revoke(uuid.uuid4())


# --- accept ----------------------------------------------------------------


async def test_accept_provisions_user(db: AsyncSession) -> None:
    await _clean(db)
    admin = await _admin(db)
    repo = InvitationsRepository(db)
    created, _ = await repo.create_many([NewInvite(email="join@ex.com", role="viewer")], policy=_OPEN, invited_by=admin.id)

    inv, user = await repo.accept(created[0].token, name="Joiner")
    assert inv.status == InviteStatus.accepted
    assert inv.accepted_user_id == user.id
    assert user.email == "join@ex.com"
    assert user.name == "Joiner"
    assert user.role == UserRole.viewer


async def test_accept_unknown_inactive_expired(db: AsyncSession) -> None:
    await _clean(db)
    admin = await _admin(db)
    repo = InvitationsRepository(db)

    with pytest.raises(InvalidInvitationError):
        await repo.accept("no-such-token")

    revoked = Invitation(email="x@ex.com", name="X", role=UserRole.member, token="tok-revoked",
                         status=InviteStatus.revoked, invited_by=admin.id)
    db.add(revoked)
    await db.flush()
    with pytest.raises(InvitationInactiveError):
        await repo.accept("tok-revoked")

    past = datetime.now(timezone.utc) - timedelta(days=1)
    expired = Invitation(email="y@ex.com", name="Y", role=UserRole.member, token="tok-expired",
                         status=InviteStatus.pending, invited_by=admin.id, expires_at=past)
    db.add(expired)
    await db.flush()
    with pytest.raises(InvitationExpiredError):
        await repo.accept("tok-expired")


async def test_accept_reuses_existing_user(db: AsyncSession) -> None:
    await _clean(db)
    admin = await _admin(db)
    existing = User(email="known@ex.com", name="Known", role=UserRole.member)
    db.add(existing)
    # A pending invite whose email already belongs to a user (create_many would
    # skip a member, so build the row directly to reach the accept path).
    inv_row = Invitation(email="known@ex.com", name="Known", role=UserRole.member,
                         token="tok-known", status=InviteStatus.pending, invited_by=admin.id)
    db.add(inv_row)
    await db.flush()

    inv, user = await InvitationsRepository(db).accept("tok-known")
    assert user.id == existing.id
    assert inv.status == InviteStatus.accepted
    count = await db.execute(select(func.count(User.id)).where(func.lower(User.email) == "known@ex.com"))
    assert count.scalar_one() == 1


# --- pure validity helper --------------------------------------------------


async def test_invitation_is_valid(db: AsyncSession) -> None:
    now = datetime.now(timezone.utc)
    pending_future = Invitation(email="a@e.com", token="t1", status=InviteStatus.pending,
                                invited_by=uuid.uuid4(), expires_at=now + timedelta(days=1))
    pending_past = Invitation(email="b@e.com", token="t2", status=InviteStatus.pending,
                              invited_by=uuid.uuid4(), expires_at=now - timedelta(days=1))
    accepted = Invitation(email="c@e.com", token="t3", status=InviteStatus.accepted,
                          invited_by=uuid.uuid4())
    assert invitation_is_valid(pending_future) is True
    assert invitation_is_valid(pending_past) is False
    assert invitation_is_valid(accepted) is False
