"""Initial schema.

Revision ID: 001
Revises: -
Create Date: 2026-08-31
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "001"
down_revision = None
branch_labels = None
depends_on = None


def _create_embedding_table(name: str) -> None:
    """Create a per-source-type embedding table with HNSW and GIN indexes."""
    op.create_table(
        name,
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("source_id", UUID(as_uuid=True), sa.ForeignKey("data_sources.id"), nullable=False),
        sa.Column("source_ref", sa.Text(), nullable=False),
        sa.Column("embedding", sa.Column("embedding", sa.Text()), nullable=True),  # pgvector applied below
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("raw_summary", sa.Text(), server_default=""),
        sa.Column("metadata", JSONB, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    # Drop the placeholder text column and add the real vector column
    op.execute(f"ALTER TABLE {name} DROP COLUMN embedding")
    op.execute(f"ALTER TABLE {name} ADD COLUMN embedding vector(1536)")

    # HNSW index for approximate nearest neighbor search
    op.execute(
        f"CREATE INDEX ix_{name}_embedding_hnsw ON {name} "
        f"USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
    )
    # GIN index on metadata JSONB
    op.execute(f"CREATE INDEX ix_{name}_metadata_gin ON {name} USING gin (metadata)")
    # B-tree indexes
    op.create_index(f"ix_{name}_source_id", name, ["source_id"])
    op.create_index(f"ix_{name}_source_ref", name, ["source_ref"])


def upgrade() -> None:
    # Enable pgvector extension
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    # Users
    op.create_table(
        "users",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("email", sa.String(320), unique=True, nullable=False),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("role", sa.Enum("admin", "member", "viewer", name="user_role"), server_default="member"),
        sa.Column("oidc_sub", sa.String(512), unique=True, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )

    # Projects
    op.create_table(
        "projects",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("description", sa.Text(), server_default=""),
        sa.Column("created_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )

    # Data Sources
    op.create_table(
        "data_sources",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("type", sa.Enum("slack", "code", "wiki", "custom", name="source_type"), nullable=False),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("config", JSONB, server_default="{}"),
        sa.Column("sync_schedule", sa.String(128), nullable=True),
        sa.Column("watermark", JSONB, nullable=True),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("sync_status", sa.Enum("idle", "running", "error", name="sync_status"), server_default="idle"),
    )

    # Project Sources (join table)
    op.create_table(
        "project_sources",
        sa.Column("project_id", UUID(as_uuid=True), sa.ForeignKey("projects.id"), primary_key=True),
        sa.Column("source_id", UUID(as_uuid=True), sa.ForeignKey("data_sources.id"), primary_key=True),
    )

    # Project Members
    op.create_table(
        "project_members",
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("project_id", UUID(as_uuid=True), sa.ForeignKey("projects.id"), primary_key=True),
        sa.Column("role", sa.Enum("admin", "member", "viewer", name="project_member_role"), server_default="member"),
    )

    # API Keys
    op.create_table(
        "api_keys",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("key_hash", sa.String(512), unique=True, nullable=False),
        sa.Column("project_id", UUID(as_uuid=True), sa.ForeignKey("projects.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )

    # Audit Log
    op.create_table(
        "audit_log",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("action", sa.String(128), nullable=False),
        sa.Column("resource", sa.String(256), nullable=False),
        sa.Column("details", JSONB, server_default="{}"),
        sa.Column("ip_address", sa.String(45), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.create_index("ix_audit_log_user_id", "audit_log", ["user_id"])
    op.create_index("ix_audit_log_created_at", "audit_log", ["created_at"])

    # Term Stats
    op.create_table(
        "term_stats",
        sa.Column("term", sa.Text(), primary_key=True),
        sa.Column("df", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_docs", sa.Integer(), nullable=False, server_default="0"),
    )

    # Embedding tables (one per source type)
    for table_name in ("slack_embeddings", "code_embeddings", "wiki_embeddings", "custom_embeddings"):
        _create_embedding_table(table_name)

    # Unified view across all embedding tables
    op.execute("""
        CREATE VIEW embeddings_unified AS
        SELECT id, source_id, source_ref, embedding, content, raw_summary, metadata, created_at, updated_at, 'slack' AS source_type FROM slack_embeddings
        UNION ALL
        SELECT id, source_id, source_ref, embedding, content, raw_summary, metadata, created_at, updated_at, 'code' AS source_type FROM code_embeddings
        UNION ALL
        SELECT id, source_id, source_ref, embedding, content, raw_summary, metadata, created_at, updated_at, 'wiki' AS source_type FROM wiki_embeddings
        UNION ALL
        SELECT id, source_id, source_ref, embedding, content, raw_summary, metadata, created_at, updated_at, 'custom' AS source_type FROM custom_embeddings
    """)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS embeddings_unified")
    for table_name in ("custom_embeddings", "wiki_embeddings", "code_embeddings", "slack_embeddings"):
        op.drop_table(table_name)
    op.drop_table("term_stats")
    op.drop_table("audit_log")
    op.drop_table("api_keys")
    op.drop_table("project_members")
    op.drop_table("project_sources")
    op.drop_table("data_sources")
    op.drop_table("projects")
    op.drop_table("users")
    op.execute("DROP TYPE IF EXISTS user_role")
    op.execute("DROP TYPE IF EXISTS source_type")
    op.execute("DROP TYPE IF EXISTS sync_status")
    op.execute("DROP TYPE IF EXISTS project_member_role")
    op.execute("DROP EXTENSION IF EXISTS vector")
