"""Personal memory: notes a person asks Nexus to remember about them.

Revision ID: 024
Revises: 023

Additive and safe to run twice.
"""

from __future__ import annotations

from alembic import op

revision = "024"
down_revision = "023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_memories (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            content TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_user_memories_user ON user_memories (user_id, created_at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_memories")
