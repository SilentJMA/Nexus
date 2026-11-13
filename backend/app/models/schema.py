"""SQLAlchemy 2.0 async models for the knowledge base."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Column,
    Computed,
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
from sqlalchemy import BigInteger, Boolean, Float, Numeric, SmallInteger
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, UUID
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
    # Per-user rate-limit + daily-token-budget overrides. NULL = fall back to
    # the role tier from `config.rate_limits`; a set value replaces that tier.
    rate_limit_override: Mapped[int | None] = mapped_column(Integer, nullable=True)
    token_budget_override: Mapped[int | None] = mapped_column(Integer, nullable=True)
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
    # NULL once the creator has been erased; the project outlives them.
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
    )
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
    # Governance (migration 020): how sensitive the content is, who answers
    # for it, why it is indexed, and whether an administrator approved that.
    classification: Mapped[str] = mapped_column(String(16), default="internal", server_default="internal")
    steward_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    purpose: Mapped[str | None] = mapped_column(String(500), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
    )
    # Deletion propagation (migration 023): when indexed content was last
    # compared with what still exists at the source, and what that removed.
    last_reconcile_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_reconcile_deleted: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reconcile_warning: Mapped[str | None] = mapped_column(Text, nullable=True)
    syncs_since_reconcile: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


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
        # Postgres-maintained (migration 013); read by the FTS retrievers, never written.
        # Deferred so ORM loads don't pull the tsvector over the wire.
        content_tsv: Mapped[str | None] = mapped_column(
            TSVECTOR, Computed("to_tsvector('english', content)", persisted=True), deferred=True,
        )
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
    # NULL = does not expire (migration 019).
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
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
# Policy acceptances (migration 017)
# ---------------------------------------------------------------------------

class PolicyAcceptance(Base):
    """A user accepted one version of the acceptable-use policy."""

    __tablename__ = "policy_acceptances"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True,
    )
    policy_version: Mapped[str] = mapped_column(String(32), primary_key=True)
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


# ---------------------------------------------------------------------------
# Browser sessions (migration 018)
# ---------------------------------------------------------------------------

class UserSession(Base):
    """A signed-in browser. ``id`` is the SHA-256 of the cookie token."""

    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(256), nullable=True)

    __table_args__ = (
        Index("ix_sessions_user_id", "user_id"),
        Index("ix_sessions_expires_at", "expires_at"),
    )


class LoginState(Base):
    """One in-flight sign-in: state (hashed), nonce and PKCE verifier. Single use."""

    __tablename__ = "login_states"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    nonce: Mapped[str] = mapped_column(String(128), nullable=False)
    code_verifier: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


# ---------------------------------------------------------------------------
# Audit Log
# ---------------------------------------------------------------------------

class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # NULL once the acting user has been erased; the entry itself is kept.
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
    )
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    resource: Mapped[str] = mapped_column(String(256), nullable=False)
    details: Mapped[dict] = mapped_column(JSONB, default=dict)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    # Hash chain (migration 021; see app/audit_chain.py). NULL seq = an entry
    # written before the chain existed.
    seq: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entry_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Set when an erasure removed the person from this entry.
    redacted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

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
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
    )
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


class UserMemory(Base):
    """A note one person asked Nexus to remember about them. Private to that person."""

    __tablename__ = "user_memories"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))

    __table_args__ = (Index("ix_user_memories_user", "user_id", "created_at"),)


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


# ---------------------------------------------------------------------------
# Graph — entities, relations, communities (post-graph-rag pattern)
# ---------------------------------------------------------------------------

class Entity(Base):
    __tablename__ = "entities"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False,
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    name_embedding: Mapped[list[float]] = mapped_column(Vector(_get_embedding_dim()))
    attributes: Mapped[dict] = mapped_column(JSONB, default=dict)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    mention_count: Mapped[int] = mapped_column(Integer, default=1)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=datetime.utcnow,
    )

    __table_args__ = (
        UniqueConstraint("source_id", "name", "entity_type", name="ix_entities_source_name_type_uniq"),
        Index("ix_entities_source_id", "source_id"),
        Index("ix_entities_entity_type", "entity_type"),
    )


class Relation(Base):
    __tablename__ = "relations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False,
    )
    source_ref: Mapped[str] = mapped_column(Text, nullable=False)
    subject_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("entities.id", ondelete="CASCADE"), nullable=False,
    )
    object_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("entities.id", ondelete="CASCADE"), nullable=False,
    )
    predicate: Mapped[str] = mapped_column(String(128), nullable=False)
    fact: Mapped[str] = mapped_column(Text, nullable=False)
    fact_embedding: Mapped[list[float]] = mapped_column(Vector(_get_embedding_dim()))
    attributes: Mapped[dict] = mapped_column(JSONB, default=dict)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    superseded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("relations.id", ondelete="SET NULL"), nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=datetime.utcnow,
    )

    __table_args__ = (
        Index("ix_relations_subject_id", "subject_id"),
        Index("ix_relations_object_id", "object_id"),
        Index("ix_relations_predicate", "predicate"),
        Index("ix_relations_source_id", "source_id"),
        Index("ix_relations_validity", "valid_from", "valid_to"),
    )


class Community(Base):
    __tablename__ = "communities"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    level: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="")
    summary_embedding: Mapped[list[float]] = mapped_column(Vector(_get_embedding_dim()))
    entity_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)), default=list)
    size: Mapped[int] = mapped_column(Integer, default=0)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("communities.id", ondelete="SET NULL"), nullable=True,
    )
    rebuilt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))

    __table_args__ = (Index("ix_communities_level", "level"),)


# ---------------------------------------------------------------------------
# TokenUsage — one row per LLM call, per user, with derived $-cost.
# Enables the admin cost dashboard + instance-wide daily $ cap
# (Redis counters cover per-user hot-path budgets; this table is durable).
# ---------------------------------------------------------------------------

class TokenUsage(Base):
    __tablename__ = "token_usage"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
    )
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(256), default="")
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_read: Mapped[int] = mapped_column(Integer, default=0)
    cache_write: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Numeric(12, 6), default=0.0)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"),
    )

    __table_args__ = (
        Index("ix_token_usage_occurred_at", "occurred_at"),
        Index("ix_token_usage_user_id", "user_id"),
        Index("ix_token_usage_provider", "provider"),
    )


# ---------------------------------------------------------------------------
# Answer quality (migration 013)
# ---------------------------------------------------------------------------

class QueryEvaluation(Base):
    """One row per answered query: heuristic scores, LLM-judge scores, feedback."""

    __tablename__ = "query_evaluations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True,
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversation_messages.id", ondelete="SET NULL"), nullable=True,
    )
    project_ids: Mapped[list] = mapped_column(JSONB, default=list)
    query: Mapped[str | None] = mapped_column(Text, nullable=True)
    answer: Mapped[str | None] = mapped_column(Text, nullable=True)

    citation_coverage: Mapped[float | None] = mapped_column(Float, nullable=True)
    citation_validity: Mapped[float | None] = mapped_column(Float, nullable=True)
    groundedness: Mapped[float | None] = mapped_column(Float, nullable=True)
    relevance: Mapped[float | None] = mapped_column(Float, nullable=True)
    overall: Mapped[float | None] = mapped_column(Float, nullable=True)

    evidence_count: Mapped[int] = mapped_column(Integer, default=0)
    evidence_used: Mapped[int] = mapped_column(Integer, default=0)
    top_evidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    abstained: Mapped[bool] = mapped_column(Boolean, default=False)
    cached: Mapped[bool] = mapped_column(Boolean, default=False)
    flags: Mapped[list] = mapped_column(JSONB, default=list)

    # skipped | pending | done | failed
    judge_status: Mapped[str] = mapped_column(String(16), default="skipped")
    judge_model: Mapped[str] = mapped_column(String(256), default="")
    judge_rationale: Mapped[str] = mapped_column(Text, default="")
    unsupported_claims: Mapped[list] = mapped_column(JSONB, default=list)

    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # User feedback: 1 = helpful, -1 = not helpful.
    feedback: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    feedback_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    feedback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))

    __table_args__ = (
        Index("ix_query_evaluations_created_at", "created_at"),
        Index("ix_query_evaluations_user_id", "user_id"),
        Index("ix_query_evaluations_message_id", "message_id"),
        Index("ix_query_evaluations_overall", "overall"),
    )


class GuardrailEvent(Base):
    """One row per guardrail finding (blocked, redacted or flagged)."""

    __tablename__ = "guardrail_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
    )
    evaluation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("query_evaluations.id", ondelete="SET NULL"), nullable=True,
    )
    stage: Mapped[str] = mapped_column(String(16), nullable=False)
    rule: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    detail: Mapped[str] = mapped_column(String(512), default="")
    # Secret-free preview of the query that triggered the finding.
    query_preview: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))

    __table_args__ = (
        Index("ix_guardrail_events_created_at", "created_at"),
        Index("ix_guardrail_events_rule", "rule"),
    )
