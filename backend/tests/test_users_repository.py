"""Unit tests for the Users repository.

These exercise the domain invariants (last-admin protection, self-delete guard,
unique email, related-row cleanup) directly through ``UsersRepository`` -- no
FastAPI, no HTTP. The interface is the test surface. Each test runs in the
function-scoped ``db`` session and is rolled back on teardown.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import ApiKey, User, UserRole
from app.repositories.errors import (
    EmailExistsError,
    LastAdminError,
    SelfDeleteError,
    UserNotFoundError,
)
from app.repositories.users import UsersRepository


async def _clean(db: AsyncSession) -> None:
    """Wipe user-related rows to a clean slate inside the test transaction.

    Rolled back on teardown, so the session-scoped seed user is restored. Order
    respects the foreign keys that reference ``users``.
    """
    from sqlalchemy import text

    for tbl in ("api_keys", "project_members", "invitations", "project_sources",
                "projects", "data_sources", "users"):
        await db.execute(text(f"DELETE FROM {tbl}"))
    await db.flush()


async def _make(db: AsyncSession, email: str, role: UserRole) -> User:
    user = User(email=email, name=email.split("@")[0], role=role)
    db.add(user)
    await db.flush()
    return user


# --- create ----------------------------------------------------------------


async def test_create_then_list(db: AsyncSession) -> None:
    await _clean(db)
    repo = UsersRepository(db)

    created = await repo.create(email="Ada@Example.com", name="  Ada  ", role="member")
    assert created.email == "ada@example.com"  # normalized
    assert created.name == "Ada"  # trimmed
    assert created.role == UserRole.member

    rows = await repo.list_with_stats()
    assert [r.user.email for r in rows] == ["ada@example.com"]
    assert rows[0].api_key_count == 0
    assert rows[0].last_active_at is None


async def test_create_duplicate_email_raises(db: AsyncSession) -> None:
    await _clean(db)
    repo = UsersRepository(db)
    await repo.create(email="dup@example.com", name="First", role="member")

    with pytest.raises(EmailExistsError):
        # Case-insensitive: the normalized email already exists.
        await repo.create(email="DUP@example.com", name="Second", role="viewer")


# --- update ----------------------------------------------------------------


async def test_update_name_and_role(db: AsyncSession) -> None:
    await _clean(db)
    await _make(db, "admin@example.com", UserRole.admin)  # keep an admin around
    repo = UsersRepository(db)
    target = await repo.create(email="member@example.com", name="Member", role="member")

    updated = await repo.update(target.id, name="Renamed", role="viewer")
    assert updated.name == "Renamed"
    assert updated.role == UserRole.viewer


async def test_update_missing_user_raises(db: AsyncSession) -> None:
    await _clean(db)
    with pytest.raises(UserNotFoundError):
        await UsersRepository(db).update(uuid.uuid4(), name="Nobody")


async def test_cannot_demote_last_admin(db: AsyncSession) -> None:
    await _clean(db)
    admin = await _make(db, "solo-admin@example.com", UserRole.admin)
    repo = UsersRepository(db)
    assert await repo.count_admins() == 1

    with pytest.raises(LastAdminError):
        await repo.update(admin.id, role="member")


async def test_can_demote_admin_when_another_exists(db: AsyncSession) -> None:
    await _clean(db)
    a1 = await _make(db, "admin1@example.com", UserRole.admin)
    await _make(db, "admin2@example.com", UserRole.admin)
    repo = UsersRepository(db)

    updated = await repo.update(a1.id, role="member")
    assert updated.role == UserRole.member
    assert await repo.count_admins() == 1


# --- delete ----------------------------------------------------------------


async def test_cannot_delete_self(db: AsyncSession) -> None:
    await _clean(db)
    me = await _make(db, "me@example.com", UserRole.admin)
    with pytest.raises(SelfDeleteError):
        await UsersRepository(db).delete(me.id, acting_user_id=me.id)


async def test_cannot_delete_last_admin(db: AsyncSession) -> None:
    await _clean(db)
    admin = await _make(db, "last-admin@example.com", UserRole.admin)
    actor = uuid.uuid4()  # someone else
    with pytest.raises(LastAdminError):
        await UsersRepository(db).delete(admin.id, acting_user_id=actor)


async def test_delete_missing_user_raises(db: AsyncSession) -> None:
    await _clean(db)
    await _make(db, "admin@example.com", UserRole.admin)
    with pytest.raises(UserNotFoundError):
        await UsersRepository(db).delete(uuid.uuid4(), acting_user_id=uuid.uuid4())


async def test_delete_clears_related_rows(db: AsyncSession) -> None:
    await _clean(db)
    await _make(db, "admin@example.com", UserRole.admin)  # so target isn't last admin
    member = await _make(db, "member@example.com", UserRole.member)
    db.add(ApiKey(user_id=member.id, key_hash="hash-" + uuid.uuid4().hex))
    await db.flush()

    repo = UsersRepository(db)
    deleted = await repo.delete(member.id, acting_user_id=uuid.uuid4())
    assert deleted.email == "member@example.com"

    assert await repo.get(member.id) is None
    remaining_keys = await db.execute(
        select(func.count(ApiKey.id)).where(ApiKey.user_id == member.id)
    )
    assert remaining_keys.scalar_one() == 0
