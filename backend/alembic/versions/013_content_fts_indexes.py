"""Stored tsvector column + GIN full-text index on embedding-table content.

Revision ID: 013
Revises: 012

Adds ``content_tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', content))
STORED`` to each of the four embedding tables, a GIN index
``ix_<table>_content_fts`` on it, and exposes it through ``embeddings_unified``.

The fulltext / slack_fts retrievers read ``content_tsv`` instead of calling
``to_tsvector`` per row, which removes re-tokenising from every query (about half
the per-row cost of the cross-source fulltext scan) and lets ``@@`` use the index.
Results are identical: the stored value is exactly what the expression computed.

Lock impact: adding a STORED generated column rewrites the table under an
ACCESS EXCLUSIVE lock — both search reads and sync writes on that table block
until the migration commits (Alembic runs the upgrade in one transaction, so
the locks accumulate across all four tables). The GIN builds follow under the
same lock. Neither step can run CONCURRENTLY here. Expect roughly 20-30 s per
~100 MB of embedding-table data (measured: 18 s rewrite for 70 MB); the tables
also grow ~50% (the stored tsvector). Schedule it in a maintenance window on a
large corpus.
"""

from __future__ import annotations

from alembic import op

revision = "013"
down_revision = "012"
branch_labels = None
depends_on = None

TABLES = ["slack_embeddings", "code_embeddings", "wiki_embeddings", "custom_embeddings"]

_VIEW_COLUMNS = "id, source_id, source_ref, embedding, content, raw_summary, metadata, created_at, updated_at"


def _view_sql(with_tsv: bool) -> str:
    extra = ", content_tsv" if with_tsv else ""
    return "CREATE VIEW embeddings_unified AS " + " UNION ALL ".join(
        f"SELECT {_VIEW_COLUMNS}, '{t.split('_')[0]}' AS source_type{extra} FROM {t}" for t in TABLES
    )


def upgrade() -> None:
    op.execute("DROP VIEW IF EXISTS embeddings_unified")
    for table in TABLES:
        op.execute(
            f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS content_tsv tsvector "
            f"GENERATED ALWAYS AS (to_tsvector('english', content)) STORED"
        )
        op.execute(f"CREATE INDEX IF NOT EXISTS ix_{table}_content_fts ON {table} USING gin (content_tsv)")
    op.execute(_view_sql(with_tsv=True))


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS embeddings_unified")
    for table in TABLES:
        op.execute(f"DROP INDEX IF EXISTS ix_{table}_content_fts")
        op.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS content_tsv")
    op.execute(_view_sql(with_tsv=False))
