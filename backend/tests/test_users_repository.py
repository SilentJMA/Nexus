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
        await UsersRepository(db).erase(me.id, acting_user_id=me.id)


async def test_cannot_delete_last_admin(db: AsyncSession) -> None:
    await _clean(db)
    admin = await _make(db, "last-admin@example.com", UserRole.admin)
    actor = uuid.uuid4()  # someone else
    with pytest.raises(LastAdminError):
        await UsersRepository(db).erase(admin.id, acting_user_id=actor)


async def test_delete_missing_user_raises(db: AsyncSession) -> None:
    await _clean(db)
    await _make(db, "admin@example.com", UserRole.admin)
    with pytest.raises(UserNotFoundError):
        await UsersRepository(db).erase(uuid.uuid4(), acting_user_id=uuid.uuid4())


# Every column in the database that is a foreign key to users.id.
_USER_FK_COLUMNS = """
    SELECT c.conrelid::regclass::text AS tbl, a.attname AS col
    FROM pg_constraint c
    JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey)
    WHERE c.contype = 'f' AND c.confrelid = 'users'::regclass
"""


async def _references_to(db: AsyncSession, user_id: uuid.UUID) -> dict[str, int]:
    from sqlalchemy import text

    found: dict[str, int] = {}
    for tbl, col in (await db.execute(text(_USER_FK_COLUMNS))).all():
        n = (await db.execute(text(f"SELECT count(*) FROM {tbl} WHERE {col} = :u"), {"u": user_id})).scalar_one()
        if n:
            found[f"{tbl}.{col}"] = n
    return found


async def test_erase_removes_text_and_keeps_anonymous_records(db: AsyncSession) -> None:
    from sqlalchemy import text

    from app.models.schema import (
        AuditLog,
        Conversation,
        ConversationMessage,
        GuardrailEvent,
        Invitation,
        Project,
        ProjectMember,
        QueryEvaluation,
        TokenUsage,
    )
    from app.repositories.users import user_pseudonym

    await _clean(db)
    admin = await _make(db, "admin@example.com", UserRole.admin)
    member = await _make(db, "member@example.com", UserRole.member)
    uid = member.id

    project = Project(name="Theirs", description="", created_by=uid)
    db.add(project)
    await db.flush()
    conv = Conversation(user_id=uid, title="What is our refund policy?")
    db.add(conv)
    await db.flush()
    db.add_all([
        ProjectMember(user_id=uid, project_id=project.id),
        ApiKey(user_id=uid, key_hash="hash-" + uuid.uuid4().hex),
        ConversationMessage(conversation_id=conv.id, role="user", content="What is our refund policy?"),
        AuditLog(user_id=uid, action="query", resource=f"conversations/{conv.id}",
                 details={"query": "What is our refund policy?", "results": 3}, ip_address="10.0.0.9"),
        AuditLog(user_id=admin.id, action="create_user", resource=f"users/{uid}",
                 details={"email": "member@example.com", "role": "member"}),
        TokenUsage(user_id=uid, provider="stub", model="m", input_tokens=5, output_tokens=7),
        Invitation(email="member@example.com", token="t-" + uuid.uuid4().hex, invited_by=admin.id,
                   accepted_user_id=uid),
        Invitation(email="someone@example.com", token="t-" + uuid.uuid4().hex, invited_by=uid),
    ])
    evaluation = QueryEvaluation(user_id=uid, conversation_id=conv.id,
                                 query="What is our refund policy?", answer="Thirty days.")
    db.add(evaluation)
    await db.flush()
    db.add(GuardrailEvent(user_id=uid, evaluation_id=evaluation.id, stage="input", rule="secret",
                          action="redact", query_preview="What is our refund policy?"))
    await db.flush()

    receipt = await UsersRepository(db).erase(uid, acting_user_id=admin.id)

    assert receipt.pseudonym == user_pseudonym(uid)
    assert "member" not in receipt.pseudonym and "@" not in str(receipt.counts)
    assert await _references_to(db, uid) == {}

    count = lambda sql: db.execute(text(sql))  # noqa: E731
    assert (await count("SELECT count(*) FROM query_evaluations")).scalar_one() == 0
    assert (await count("SELECT count(*) FROM guardrail_events")).scalar_one() == 0
    assert (await count("SELECT count(*) FROM conversations")).scalar_one() == 0
    assert (await count("SELECT count(*) FROM conversation_messages")).scalar_one() == 0
    assert (await count("SELECT count(*) FROM invitations")).scalar_one() == 0

    own = (await db.execute(text(
        "SELECT user_id, details, ip_address FROM audit_log WHERE action = 'query'"))).one()
    assert own.user_id is None and own.ip_address is None
    assert "query" not in own.details and own.details["results"] == 3
    about = (await db.execute(text(
        "SELECT details FROM audit_log WHERE action = 'create_user'"))).scalar_one()
    assert "email" not in about and about["role"] == "member"

    usage = (await db.execute(text("SELECT user_id, input_tokens FROM token_usage"))).one()
    assert usage.user_id is None and usage.input_tokens == 5
    kept = (await db.execute(text("SELECT created_by FROM projects WHERE name = 'Theirs'"))).one()
    assert kept.created_by is None

    # Nothing anywhere still spells the address.
    leftovers = (await db.execute(text(
        "SELECT count(*) FROM audit_log WHERE details::text ILIKE '%member@example.com%'"))).scalar_one()
    assert leftovers == 0

    with pytest.raises(UserNotFoundError):
        await UsersRepository(db).erase(uid, acting_user_id=admin.id)


async def test_erase_clears_related_rows(db: AsyncSession) -> None:
    await _clean(db)
    await _make(db, "admin@example.com", UserRole.admin)  # so target isn't last admin
    member = await _make(db, "member@example.com", UserRole.member)
    db.add(ApiKey(user_id=member.id, key_hash="hash-" + uuid.uuid4().hex))
    await db.flush()

    repo = UsersRepository(db)
    receipt = await repo.erase(member.id, acting_user_id=uuid.uuid4())
    assert receipt.counts["api_keys"] == 1

    assert await repo.get(member.id) is None
    remaining_keys = await db.execute(
        select(func.count(ApiKey.id)).where(ApiKey.user_id == member.id)
    )
    assert remaining_keys.scalar_one() == 0
