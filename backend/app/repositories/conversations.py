"""Conversations repository.

A deep module over the ``conversations`` aggregate. Every operation is
user-scoped: a conversation owned by another user is indistinguishable from one
that does not exist, so the ownership check and the "not found" behaviour live in
one place. Hides the message-count subquery, the ordered message load, and the
delete cascade behind a small interface.

Methods ``flush`` but never ``commit``; the caller owns the unit of work.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import Conversation, ConversationMessage
from app.repositories.errors import ConversationNotFoundError


@dataclass(frozen=True)
class ConversationWithCount:
    conversation: Conversation
    message_count: int


@dataclass(frozen=True)
class ConversationWithMessages:
    conversation: Conversation
    messages: list[ConversationMessage]


class ConversationsRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    # --- reads -------------------------------------------------------------

    async def list_for_user(
        self, user_id: UUID, *, limit: int = 50
    ) -> list[ConversationWithCount]:
        count_sub = (
            select(func.count(ConversationMessage.id))
            .where(ConversationMessage.conversation_id == Conversation.id)
            .scalar_subquery()
        )
        result = await self._db.execute(
            select(Conversation, count_sub)
            .where(Conversation.user_id == user_id)
            .order_by(Conversation.updated_at.desc())
            .limit(min(limit, 200))
        )
        return [ConversationWithCount(conversation=c, message_count=n or 0) for c, n in result.all()]

    async def message_count(self, conversation_id: UUID) -> int:
        result = await self._db.execute(
            select(func.count(ConversationMessage.id)).where(
                ConversationMessage.conversation_id == conversation_id
            )
        )
        return int(result.scalar() or 0)

    async def get_for_user(self, conversation_id: UUID, user_id: UUID) -> Conversation | None:
        """A conversation the user owns, or None (not-owned reads as absent)."""
        result = await self._db.execute(
            select(Conversation).where(
                Conversation.id == conversation_id, Conversation.user_id == user_id
            )
        )
        return result.scalar_one_or_none()

    async def get_with_messages(
        self, conversation_id: UUID, user_id: UUID
    ) -> ConversationWithMessages:
        conv = await self.get_for_user(conversation_id, user_id)
        if conv is None:
            raise ConversationNotFoundError()
        result = await self._db.execute(
            select(ConversationMessage)
            .where(ConversationMessage.conversation_id == conv.id)
            .order_by(ConversationMessage.created_at)
        )
        return ConversationWithMessages(conversation=conv, messages=list(result.scalars().all()))

    # --- mutations ---------------------------------------------------------

    async def rename(self, conversation_id: UUID, user_id: UUID, *, title: str) -> Conversation:
        conv = await self.get_for_user(conversation_id, user_id)
        if conv is None:
            raise ConversationNotFoundError()
        conv.title = title.strip()
        await self._db.flush()
        return conv

    async def delete(self, conversation_id: UUID, user_id: UUID) -> Conversation:
        conv = await self.get_for_user(conversation_id, user_id)
        if conv is None:
            raise ConversationNotFoundError()
        await self._db.execute(
            delete(ConversationMessage).where(
                ConversationMessage.conversation_id == conv.id
            )
        )
        await self._db.delete(conv)
        await self._db.flush()
        return conv
