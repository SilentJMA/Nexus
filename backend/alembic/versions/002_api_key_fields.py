"""Add name, key_prefix, last_used_at to api_keys.

Revision ID: 002
Revises: 001
Create Date: 2026-09-01
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "002"
down_revision = "001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("api_keys", sa.Column("name", sa.String(256), nullable=False, server_default=""))
    op.add_column("api_keys", sa.Column("key_prefix", sa.String(12), nullable=False, server_default=""))
    op.add_column("api_keys", sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("api_keys", "last_used_at")
    op.drop_column("api_keys", "key_prefix")
    op.drop_column("api_keys", "name")
