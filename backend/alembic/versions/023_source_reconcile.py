"""Deletion propagation: when a source was last reconciled and what it removed.

Revision ID: 023
Revises: 022

Additive and safe to run twice.
"""

from __future__ import annotations

from alembic import op

revision = "023"
down_revision = "022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE data_sources ADD COLUMN IF NOT EXISTS last_reconcile_at TIMESTAMPTZ")
    op.execute("ALTER TABLE data_sources ADD COLUMN IF NOT EXISTS last_reconcile_deleted INTEGER")
    op.execute("ALTER TABLE data_sources ADD COLUMN IF NOT EXISTS reconcile_warning TEXT")
    op.execute("ALTER TABLE data_sources ADD COLUMN IF NOT EXISTS syncs_since_reconcile INTEGER NOT NULL DEFAULT 0")


def downgrade() -> None:
    for column in ("syncs_since_reconcile", "reconcile_warning", "last_reconcile_deleted", "last_reconcile_at"):
        op.execute(f"ALTER TABLE data_sources DROP COLUMN IF EXISTS {column}")
