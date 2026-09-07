"""Resize embedding vector columns to match configured embedding_dim.

Revision ID: 007
Revises: 006
"""

import os

from alembic import op

revision = "007"
down_revision = "006"

TABLES = ["slack_embeddings", "code_embeddings", "wiki_embeddings", "custom_embeddings"]


def _get_dim() -> int:
    """Read dimension from EMBEDDING_DIM env var or config.yaml providers.embedding_dim."""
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


_VIEW_SQL = """
CREATE VIEW embeddings_unified AS
SELECT id, source_id, source_ref, embedding, content, raw_summary, metadata, created_at, updated_at, 'slack' AS source_type FROM slack_embeddings
UNION ALL
SELECT id, source_id, source_ref, embedding, content, raw_summary, metadata, created_at, updated_at, 'code' AS source_type FROM code_embeddings
UNION ALL
SELECT id, source_id, source_ref, embedding, content, raw_summary, metadata, created_at, updated_at, 'wiki' AS source_type FROM wiki_embeddings
UNION ALL
SELECT id, source_id, source_ref, embedding, content, raw_summary, metadata, created_at, updated_at, 'custom' AS source_type FROM custom_embeddings
"""


def upgrade() -> None:
    dim = _get_dim()
    op.execute("DROP VIEW IF EXISTS embeddings_unified")
    for table in TABLES:
        op.execute(f"DROP INDEX IF EXISTS ix_{table}_embedding_hnsw")
        op.execute(f"DELETE FROM {table} WHERE array_length(embedding::real[], 1) IS DISTINCT FROM {dim}")
        op.execute(f"ALTER TABLE {table} ALTER COLUMN embedding TYPE vector({dim})")
        op.execute(
            f"CREATE INDEX ix_{table}_embedding_hnsw ON {table} "
            f"USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
        )
    op.execute(_VIEW_SQL)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS embeddings_unified")
    for table in TABLES:
        op.execute(f"DROP INDEX IF EXISTS ix_{table}_embedding_hnsw")
        op.execute(f"DELETE FROM {table}")
        op.execute(f"ALTER TABLE {table} ALTER COLUMN embedding TYPE vector(1536)")
        op.execute(
            f"CREATE INDEX ix_{table}_embedding_hnsw ON {table} "
            f"USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
        )
    op.execute(_VIEW_SQL)
