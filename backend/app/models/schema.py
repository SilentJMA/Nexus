"""SQLAlchemy 2.0 async models for the knowledge base."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class SourceType(str, enum.Enum):
    slack = "slack"
    code = "code"
    wiki = "wiki"
    custom = "custom"


class UserRole(str, enum.Enum):
    admin = "admin"
    member = "member"
    viewer = "viewer"


class ProjectMemberRole(str, enum.Enum):
    admin = "admin"
    member = "member"
    viewer = "viewer"


class SyncStatus(str, enum.Enum):
    idle = "idle"
    running = "running"
    error = "error"


class InviteStatus(str, enum.Enum):
    pending = "pending"
    accepted = "accepted"
    revoked = "revoked"
    expired = "expired"


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------

class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[UserRole] = mapped_column(Enum(UserRole, name="user_role"), default=UserRole.member)
    oidc_sub: Mapped[str | None] = mapped_column(String(512), unique=True, nullable=True)
    preferences: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))

    api_keys: Mapped[list[ApiKey]] = relationship("ApiKey", back_populates="user")
    project_memberships: Mapped[list[ProjectMember]] = relationship("ProjectMember", back_populates="user")


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------

class Project(Base):
    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))

    sources: Mapped[list[ProjectSource]] = relationship("ProjectSource", back_populates="project")
    members: Mapped[list[ProjectMember]] = relationship("ProjectMember", back_populates="project")


class ProjectSource(Base):
    __tablename__ = "project_sources"

    project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id"), primary_key=True)
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("data_sources.id"), primary_key=True)

    project: Mapped[Project] = relationship("Project", back_populates="sources")
    source: Mapped[DataSource] = relationship("DataSource")


class ProjectMember(Base):
    __tablename__ = "project_members"

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id"), primary_key=True)
    role: Mapped[ProjectMemberRole] = mapped_column(Enum(ProjectMemberRole, name="project_member_role"), default=ProjectMemberRole.member)

    user: Mapped[User] = relationship("User", back_populates="project_memberships")
    project: Mapped[Project] = relationship("Project", back_populates="members")


# ---------------------------------------------------------------------------
# Data Sources
# ---------------------------------------------------------------------------

class DataSource(Base):
    __tablename__ = "data_sources"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    type: Mapped[SourceType] = mapped_column(Enum(SourceType, name="source_type"), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, default=dict)
    sync_schedule: Mapped[str | None] = mapped_column(String(128), nullable=True)
    watermark: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sync_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    sync_status: Mapped[SyncStatus] = mapped_column(
        Enum(SyncStatus, name="sync_status"), default=SyncStatus.idle,
    )


# ---------------------------------------------------------------------------
# Embedding tables (one per source type, identical schema)
# ---------------------------------------------------------------------------

def _get_embedding_dim() -> int:
    """Read embedding dimension from config.yaml (providers.embedding_dim) or EMBEDDING_DIM env var."""
    import os
    env_dim = os.environ.get("EMBEDDING_DIM")
    if env_dim:
        return int(env_dim)
    try:
        from app.config import load_settings
        return load_settings().providers.embedding_dim
    except Exception:
        return 1536


def _embedding_table(tablename: str) -> type:
    """Factory for per-source-type embedding tables with identical columns."""

    class EmbeddingTable(Base):
        __abstract__ = True

        id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
        source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("data_sources.id"), nullable=False)
        source_ref: Mapped[str] = mapped_column(Text, nullable=False)
        content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
        embedding: Mapped[list[float]] = mapped_column(Vector(_get_embedding_dim()))
        content: Mapped[str] = mapped_column(Text, nullable=False)
        raw_summary: Mapped[str] = mapped_column(Text, default="")
        metadata_: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)
        created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
        updated_at: Mapped[datetime] = mapped_column(
            DateTime(timezone=True), server_default=text("now()"), onupdate=datetime.utcnow,
        )

    attrs = {
        "__tablename__": tablename,
        "__table_args__": (
            Index(f"ix_{tablename}_source_id", "source_id"),
            Index(f"ix_{tablename}_source_ref", "source_ref"),
        ),
    }
    return type(tablename.title().replace("_", ""), (EmbeddingTable,), attrs)


SlackEmbedding = _embedding_table("slack_embeddings")
CodeEmbedding = _embedding_table("code_embeddings")
WikiEmbedding = _embedding_table("wiki_embeddings")
CustomEmbedding = _embedding_table("custom_embeddings")


# ---------------------------------------------------------------------------
# API Keys
# ---------------------------------------------------------------------------

class ApiKey(Base):
    __tablename__ = "api_keys"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    key_hash: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    key_prefix: Mapped[str] = mapped_column(String(12), nullable=False, default="")
    project_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id"), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))

    user: Mapped[User] = relationship("User", back_populates="api_keys")


# ---------------------------------------------------------------------------
# Invitations
# ---------------------------------------------------------------------------

class Invitation(Base):
    __tablename__ = "invitations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    role: Mapped[UserRole] = mapped_column(Enum(UserRole, name="user_role"), default=UserRole.member)
    token: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    status: Mapped[InviteStatus] = mapped_column(
        Enum(InviteStatus, name="invite_status"), default=InviteStatus.pending, nullable=False
    )
    invited_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    accepted_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )

    __table_args__ = (
        Index("ix_invitations_email", "email"),
        Index("ix_invitations_status", "status"),
    )


# ---------------------------------------------------------------------------
# Audit Log
# ---------------------------------------------------------------------------

class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    resource: Mapped[str] = mapped_column(String(256), nullable=False)
    details: Mapped[dict] = mapped_column(JSONB, default=dict)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))

    __table_args__ = (
        Index("ix_audit_log_user_id", "user_id"),
        Index("ix_audit_log_created_at", "created_at"),
    )


# ---------------------------------------------------------------------------
# Conversations (chat history)
# ---------------------------------------------------------------------------

class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(256), nullable=False, default="New conversation")
    project_ids: Mapped[list] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=datetime.utcnow,
    )

    messages: Mapped[list[ConversationMessage]] = relationship(
        "ConversationMessage", back_populates="conversation", cascade="all, delete-orphan",
        order_by="ConversationMessage.created_at",
    )

    __table_args__ = (Index("ix_conversations_user_updated", "user_id", "updated_at"),)


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False,
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    citations: Mapped[list] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))

    conversation: Mapped[Conversation] = relationship("Conversation", back_populates="messages")

    __table_args__ = (Index("ix_conversation_messages_conv", "conversation_id", "created_at"),)


# ---------------------------------------------------------------------------
# Term Stats (for BM25 / IDF)
# ---------------------------------------------------------------------------

class TermStats(Base):
    __tablename__ = "term_stats"

    term: Mapped[str] = mapped_column(Text, primary_key=True)
    df: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_docs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
