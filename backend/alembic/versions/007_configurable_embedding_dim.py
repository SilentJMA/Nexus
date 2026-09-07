"""Resize embedding vector columns to match EMBEDDING_DIM env var.

Revision ID: 007
Revises: 006
"""

import os

from alembic import op

revision = "007"
down_revision = "006"

TABLES = ["slack_embeddings", "code_embeddings", "wiki_embeddings", "custom_embeddings"]
DIM = int(os.environ.get("EMBEDDING_DIM", "1536"))


def upgrade() -> None:
    for table in TABLES:
        # Drop HNSW index (type change would invalidate it).
        op.execute(f"DROP INDEX IF EXISTS ix_{table}_embedding_hnsw")
        # Clear rows whose dimension doesn't match — they need re-embedding.
        op.execute(f"DELETE FROM {table} WHERE array_length(embedding::real[], 1) IS DISTINCT FROM {DIM}")
        op.execute(f"ALTER TABLE {table} ALTER COLUMN embedding TYPE vector({DIM})")
        # Recreate HNSW index for the new dimension.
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
