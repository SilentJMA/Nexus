"""Tamper-evident audit trail: sequence numbers and a hash chain.

Revision ID: 021
Revises: 020

Entries written from now on carry ``seq``, ``prev_hash``, ``content_hash``
and ``entry_hash``. Entries that already exist are left as they are (no
``seq``): they predate the chain and are not covered by verification.
"""

from __future__ import annotations

from alembic import op

revision = "021"
down_revision = "020"
branch_labels = None
depends_on = None

GENESIS = "0" * 64


def upgrade() -> None:
    op.execute("ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS seq BIGINT")
    op.execute("ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS prev_hash VARCHAR(64)")
    op.execute("ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS content_hash VARCHAR(64)")
    op.execute("ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS entry_hash VARCHAR(64)")
    op.execute("ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS redacted_at TIMESTAMPTZ")
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_audit_log_seq ON audit_log (seq) WHERE seq IS NOT NULL")
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS audit_chain_head (
            id SMALLINT PRIMARY KEY CHECK (id = 1),
            seq BIGINT NOT NULL,
            entry_hash VARCHAR(64) NOT NULL
        )
        """
    )
    op.execute(f"INSERT INTO audit_chain_head (id, seq, entry_hash) VALUES (1, 0, '{GENESIS}') ON CONFLICT DO NOTHING")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS audit_chain_head")
    op.execute("DROP INDEX IF EXISTS ix_audit_log_seq")
    for column in ("redacted_at", "entry_hash", "content_hash", "prev_hash", "seq"):
        op.execute(f"ALTER TABLE audit_log DROP COLUMN IF EXISTS {column}")
