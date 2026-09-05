"""Unit tests for the Conversations repository.

Every operation is user-scoped: a conversation owned by another user reads as
absent. These exercise that ownership rule, the message-count and ordered-load
reads, rename, and the delete cascade directly through
``ConversationsRepository``. No FastAPI, no HTTP. Rolled back per test.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import (
    Conversation,
    ConversationMessage,
    User,
    UserRole,
)
from app.repositories.conversations import ConversationsRepository
from app.repositories.errors import ConversationNotFoundError


async def _clean(db: AsyncSession) -> None:
    for tbl in ("conversation_messages", "conversations", "users"):
        await db.execute(text(f"DELETE FROM {tbl}"))
    await db.flush()


async def _user(db: AsyncSession) -> User:
    u = User(email=f"{uuid.uuid4().hex}@ex.com", name="U", role=UserRole.member)
    db.add(u)
    await db.flush()
    return u


async def _conversation(db: AsyncSession, user_id, title: str = "Chat") -> Conversation:
    c = Conversation(user_id=user_id, title=title, project_ids=[])
    db.add(c)
    await db.flush()
    return c


async def _message(db: AsyncSession, conversation_id, role: str = "user") -> None:
    db.add(ConversationMessage(conversation_id=conversation_id, role=role, content="hi"))
    await db.flush()


# --- reads -----------------------------------------------------------------


async def test_list_for_user_with_counts(db: AsyncSession) -> None:
    await _clean(db)
    owner = await _user(db)
    conv = await _conversation(db, owner.id)
    await _message(db, conv.id)
    await _message(db, conv.id)

    rows = await ConversationsRepository(db).list_for_user(owner.id)
    assert len(rows) == 1
    assert rows[0].conversation.id == conv.id
    assert rows[0].message_count == 2


async def test_list_is_user_scoped(db: AsyncSession) -> None:
    await _clean(db)
    owner = await _user(db)
    other = await _user(db)
    await _conversation(db, owner.id)

    assert await ConversationsRepository(db).list_for_user(other.id) == []


async def test_get_with_messages_ordered(db: AsyncSession) -> None:
    await _clean(db)
    owner = await _user(db)
    conv = await _conversation(db, owner.id)
    await _message(db, conv.id, role="user")
    await _message(db, conv.id, role="assistant")

    detail = await ConversationsRepository(db).get_with_messages(conv.id, owner.id)
    assert detail.conversation.id == conv.id
    assert [m.role for m in detail.messages] == ["user", "assistant"]


async def test_get_with_messages_not_owned_raises(db: AsyncSession) -> None:
    await _clean(db)
    owner = await _user(db)
    other = await _user(db)
    conv = await _conversation(db, owner.id)

    # Owned by someone else -> reads as absent.
    with pytest.raises(ConversationNotFoundError):
        await ConversationsRepository(db).get_with_messages(conv.id, other.id)


# --- mutations -------------------------------------------------------------


async def test_rename(db: AsyncSession) -> None:
    await _clean(db)
    owner = await _user(db)
    conv = await _conversation(db, owner.id, title="Old")

    renamed = await ConversationsRepository(db).rename(conv.id, owner.id, title="  New  ")
    assert renamed.title == "New"


async def test_rename_not_owned_raises(db: AsyncSession) -> None:
    await _clean(db)
    owner = await _user(db)
    other = await _user(db)
    conv = await _conversation(db, owner.id)

    with pytest.raises(ConversationNotFoundError):
        await ConversationsRepository(db).rename(conv.id, other.id, title="x")


async def test_delete_cascades_messages(db: AsyncSession) -> None:
    await _clean(db)
    owner = await _user(db)
    repo = ConversationsRepository(db)
    conv = await _conversation(db, owner.id)
    await _message(db, conv.id)

    await repo.delete(conv.id, owner.id)
    assert await repo.get_for_user(conv.id, owner.id) is None
    remaining = await db.execute(
        select(func.count(ConversationMessage.id)).where(
            ConversationMessage.conversation_id == conv.id
        )
    )
    assert remaining.scalar_one() == 0


async def test_delete_not_owned_raises(db: AsyncSession) -> None:
    await _clean(db)
    owner = await _user(db)
    other = await _user(db)
    conv = await _conversation(db, owner.id)

    with pytest.raises(ConversationNotFoundError):
        await ConversationsRepository(db).delete(conv.id, other.id)
