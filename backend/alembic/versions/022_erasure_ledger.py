"""Erasure ledger: which accounts were erased, so a restored backup can erase them again.

Revision ID: 022
Revises: 021
"""

from __future__ import annotations

from alembic import op

revision = "022"
down_revision = "021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS erasure_ledger (
            id BIGSERIAL PRIMARY KEY,
            subject_id UUID NOT NULL UNIQUE,
            erased_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            actor_pseudonym VARCHAR(32) NOT NULL DEFAULT ''
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS erasure_ledger")
