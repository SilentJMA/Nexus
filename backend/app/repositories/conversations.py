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

from typing import Any
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import Conversation, ConversationMessage
from app.repositories.errors import ConversationNotFoundError, MessageNotFoundError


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

    async def get_or_create(
        self,
        user_id: UUID,
        conversation_id: str | None,
        *,
        title: str,
        project_ids: list[str] | None = None,
    ) -> Conversation:
        conv: Conversation | None = None
        if conversation_id:
            conv = await self.get_for_user(UUID(conversation_id), user_id)
        if conv is None:
            conv = Conversation(
                user_id=user_id,
                title=title,
                project_ids=project_ids,
            )
            self._db.add(conv)
            await self._db.flush()
        return conv

    async def recent_messages(
        self, conversation_id: UUID, *, limit: int = 12
    ) -> list[ConversationMessage]:
        result = await self._db.execute(
            select(ConversationMessage)
            .where(ConversationMessage.conversation_id == conversation_id)
            .order_by(ConversationMessage.created_at.desc())
            .limit(limit)
        )
        return list(reversed(result.scalars().all()))

    async def add_message(
        self,
        conversation_id: UUID,
        role: str,
        content: str,
        *,
        citations: list[dict[str, Any]] | None = None,
    ) -> ConversationMessage:
        msg = ConversationMessage(
            conversation_id=conversation_id,
            role=role,
            content=content,
            citations=citations,
        )
        self._db.add(msg)
        await self._db.flush()
        return msg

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
        from app.models.schema import QueryEvaluation

        # Evaluations hold the same question and answer text: remove them too.
        await self._db.execute(delete(QueryEvaluation).where(QueryEvaluation.conversation_id == conv.id))
        await self._db.execute(
            delete(ConversationMessage).where(
                ConversationMessage.conversation_id == conv.id
            )
        )
        await self._db.delete(conv)
        await self._db.flush()
        return conv

    async def delete_all_for_user(self, user_id: UUID) -> int:
        """Delete every conversation of ``user_id`` with the evaluations of its answers.

        Returns the number of conversations removed. Other users are untouched.
        """
        from app.models.schema import QueryEvaluation

        own = select(Conversation.id).where(Conversation.user_id == user_id)
        await self._db.execute(delete(QueryEvaluation).where(QueryEvaluation.conversation_id.in_(own)))
        result = await self._db.execute(delete(Conversation).where(Conversation.user_id == user_id))
        await self._db.flush()
        return int(result.rowcount or 0)

    async def delete_messages(
        self,
        conversation_id: UUID,
        message_id: UUID,
        user_id: UUID,
        *,
        from_point: bool = False,
    ) -> int:
        """Delete message(s) from a conversation.

        ``from_point=False`` (mode=pair): delete the target message and, if it is
        a user message, also delete the immediately following assistant message.

        ``from_point=True`` (mode=from): delete the target message and every
        message created after it — used by edit-and-rerun to truncate the tail.

        Returns the number of messages deleted.
        """
        conv = await self.get_for_user(conversation_id, user_id)
        if conv is None:
            raise ConversationNotFoundError()

        result = await self._db.execute(
            select(ConversationMessage)
            .where(
                ConversationMessage.conversation_id == conv.id,
                ConversationMessage.id == message_id,
            )
        )
        target = result.scalar_one_or_none()
        if target is None:
            raise MessageNotFoundError()
        from app.models.schema import QueryEvaluation

        if from_point:
            tail = select(ConversationMessage.id).where(
                ConversationMessage.conversation_id == conv.id,
                ConversationMessage.created_at >= target.created_at,
            )
            await self._db.execute(delete(QueryEvaluation).where(QueryEvaluation.message_id.in_(tail)))
            result = await self._db.execute(
                delete(ConversationMessage)
                .where(
                    ConversationMessage.conversation_id == conv.id,
                    ConversationMessage.created_at >= target.created_at,
                )
                .returning(ConversationMessage.id)
            )
            deleted = len(result.all())
        else:
            ids_to_delete = [target.id]
            if target.role == "user":
                next_result = await self._db.execute(
                    select(ConversationMessage)
                    .where(
                        ConversationMessage.conversation_id == conv.id,
                        ConversationMessage.created_at > target.created_at,
                    )
                    .order_by(ConversationMessage.created_at)
                    .limit(1)
                )
                next_msg = next_result.scalar_one_or_none()
                if next_msg is not None and next_msg.role == "assistant":
                    ids_to_delete.append(next_msg.id)
            await self._db.execute(delete(QueryEvaluation).where(QueryEvaluation.message_id.in_(ids_to_delete)))
            result = await self._db.execute(
                delete(ConversationMessage)
                .where(ConversationMessage.id.in_(ids_to_delete))
                .returning(ConversationMessage.id)
            )
            deleted = len(result.all())

        await self._db.flush()
        return deleted
