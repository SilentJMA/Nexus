"""Graph-augmented retrieval — entities, relations, communities.

Revision ID: 009
Revises: 008

Adds three tables to store the entity/relation graph extracted from ingested
documents. Everything stays in Postgres + pgvector (post-graph-rag pattern).

- entities: canonical named entities with a name embedding (for entity linking
  by similarity) and a JSONB attribute bag.
- relations: subject-predicate-object edges between entities, bi-temporal
  (valid_from / valid_to + superseded_by) so newer facts can supersede older
  ones without deleting history.
- communities: Louvain community detection results with an LLM-generated
  summary and its embedding (for broad-question retrieval).
"""

from __future__ import annotations

import os

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID

revision = "009"
down_revision = "008"
branch_labels = None
depends_on = None


def _get_dim() -> int:
    env_dim = os.environ.get("EMBEDDING_DIM")
    if env_dim:
        return int(env_dim)
    try:
        import yaml
        config_path = os.environ.get("DK_CONFIG_PATH", "../config.yaml")
        with open(config_path) as f:
            raw = yaml.safe_load(f) or {}
        return int(raw.get("providers", {}).get("embedding_dim", 1536))
    except Exception:
        return 1536


def upgrade() -> None:
    dim = _get_dim()

    # ------------------------------------------------------------------
    # entities
    # ------------------------------------------------------------------
    op.create_table(
        "entities",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("source_id", UUID(as_uuid=True), sa.ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("entity_type", sa.String(64), nullable=False),
        sa.Column("description", sa.Text(), server_default=""),
        sa.Column("attributes", JSONB, server_default="{}"),
        sa.Column("confidence", sa.Float(), server_default="1.0"),
        sa.Column("mention_count", sa.Integer(), server_default="1"),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.execute(f"ALTER TABLE entities ADD COLUMN name_embedding vector({dim})")
    op.execute(
        "CREATE INDEX ix_entities_name_embedding_hnsw ON entities "
        "USING hnsw (name_embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
    )
    op.execute("CREATE INDEX ix_entities_attributes_gin ON entities USING gin (attributes)")
    # docker/postgres/init.sql enables pg_trgm, but a native Postgres install
    # (no Docker) only gets what the migrations create.
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute("CREATE INDEX ix_entities_name_trgm ON entities USING gin (name gin_trgm_ops)")
    op.create_index("ix_entities_source_id", "entities", ["source_id"])
    op.create_index("ix_entities_entity_type", "entities", ["entity_type"])
    op.create_index(
        "ix_entities_source_name_type_uniq",
        "entities",
        ["source_id", "name", "entity_type"],
        unique=True,
    )

    # ------------------------------------------------------------------
    # relations
    # ------------------------------------------------------------------
    op.create_table(
        "relations",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("source_id", UUID(as_uuid=True), sa.ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_ref", sa.Text(), nullable=False),
        sa.Column("subject_id", UUID(as_uuid=True), sa.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("object_id", UUID(as_uuid=True), sa.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("predicate", sa.String(128), nullable=False),
        sa.Column("fact", sa.Text(), nullable=False),
        sa.Column("attributes", JSONB, server_default="{}"),
        sa.Column("confidence", sa.Float(), server_default="1.0"),
        sa.Column("valid_from", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("superseded_by", UUID(as_uuid=True), sa.ForeignKey("relations.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.execute(f"ALTER TABLE relations ADD COLUMN fact_embedding vector({dim})")
    op.execute(
        "CREATE INDEX ix_relations_fact_embedding_hnsw ON relations "
        "USING hnsw (fact_embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
    )
    op.execute("CREATE INDEX ix_relations_attributes_gin ON relations USING gin (attributes)")
    op.create_index("ix_relations_subject_id", "relations", ["subject_id"])
    op.create_index("ix_relations_object_id", "relations", ["object_id"])
    op.create_index("ix_relations_predicate", "relations", ["predicate"])
    op.create_index("ix_relations_source_id", "relations", ["source_id"])
    op.create_index("ix_relations_validity", "relations", ["valid_from", "valid_to"])

    # ------------------------------------------------------------------
    # communities
    # ------------------------------------------------------------------
    op.create_table(
        "communities",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("level", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), server_default=""),
        sa.Column("entity_ids", ARRAY(UUID(as_uuid=True)), nullable=False, server_default="{}"),
        sa.Column("size", sa.Integer(), server_default="0"),
        sa.Column("parent_id", UUID(as_uuid=True), sa.ForeignKey("communities.id", ondelete="SET NULL"), nullable=True),
        sa.Column("rebuilt_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.execute(f"ALTER TABLE communities ADD COLUMN summary_embedding vector({dim})")
    op.execute(
        "CREATE INDEX ix_communities_summary_embedding_hnsw ON communities "
        "USING hnsw (summary_embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
    )
    op.execute("CREATE INDEX ix_communities_entity_ids_gin ON communities USING gin (entity_ids)")
    op.create_index("ix_communities_level", "communities", ["level"])


def downgrade() -> None:
    op.drop_table("communities")
    op.drop_table("relations")
    op.drop_table("entities")
