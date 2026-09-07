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


def upgrade() -> None:
    dim = _get_dim()
    for table in TABLES:
        op.execute(f"DROP INDEX IF EXISTS ix_{table}_embedding_hnsw")
        op.execute(f"DELETE FROM {table} WHERE array_length(embedding::real[], 1) IS DISTINCT FROM {dim}")
        op.execute(f"ALTER TABLE {table} ALTER COLUMN embedding TYPE vector({dim})")
        op.execute(
            f"CREATE INDEX ix_{table}_embedding_hnsw ON {table} "
            f"USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
        )


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP INDEX IF EXISTS ix_{table}_embedding_hnsw")
        op.execute(f"DELETE FROM {table}")
        op.execute(f"ALTER TABLE {table} ALTER COLUMN embedding TYPE vector(1536)")
        op.execute(
            f"CREATE INDEX ix_{table}_embedding_hnsw ON {table} "
            f"USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
        )
