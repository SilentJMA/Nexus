"""Record who accepted which version of the acceptable-use policy.

Revision ID: 017
Revises: 016
"""

from __future__ import annotations

from alembic import op

revision = "017"
down_revision = "016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS policy_acceptances (
            user_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            policy_version VARCHAR(32) NOT NULL,
            accepted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, policy_version)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS policy_acceptances")
