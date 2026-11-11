"""Source governance: classification, steward, purpose, approval.

Revision ID: 020
Revises: 019

Sources that exist when this runs are marked approved, so turning on
``governance.require_source_approval`` later does not stop syncs that are
already running. Safe to run twice: the grandfathering only happens the first
time, when the column is added.
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import text

revision = "020"
down_revision = "019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    had_approval = bind.execute(text(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_name = 'data_sources' AND column_name = 'approved_at'"
    )).first() is not None

    op.execute("ALTER TABLE data_sources ADD COLUMN IF NOT EXISTS classification VARCHAR(16) NOT NULL DEFAULT 'internal'")
    op.execute("ALTER TABLE data_sources ADD COLUMN IF NOT EXISTS steward_email VARCHAR(320)")
    op.execute("ALTER TABLE data_sources ADD COLUMN IF NOT EXISTS purpose VARCHAR(500)")
    op.execute("ALTER TABLE data_sources ADD COLUMN IF NOT EXISTS approved_at TIMESTAMPTZ")
    op.execute(
        "ALTER TABLE data_sources ADD COLUMN IF NOT EXISTS approved_by UUID "
        "REFERENCES users (id) ON DELETE SET NULL"
    )
    if not had_approval:
        op.execute("UPDATE data_sources SET approved_at = now() WHERE approved_at IS NULL")


def downgrade() -> None:
    for column in ("approved_by", "approved_at", "purpose", "steward_email", "classification"):
        op.execute(f"ALTER TABLE data_sources DROP COLUMN IF EXISTS {column}")
