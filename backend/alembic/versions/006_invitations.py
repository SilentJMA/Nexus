"""Add invitations table for admin-issued user invites.

Revision ID: 006
Revises: 005
Create Date: 2026-09-03
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "006"
down_revision = "005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    invite_status = postgresql.ENUM(
        "pending", "accepted", "revoked", "expired", name="invite_status", create_type=False
    )
    postgresql.ENUM(
        "pending", "accepted", "revoked", "expired", name="invite_status"
    ).create(op.get_bind(), checkfirst=True)

    op.create_table(
        "invitations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("name", sa.String(256), nullable=False, server_default=""),
        # Reuse the existing user_role enum; don't recreate the type.
        sa.Column(
            "role",
            postgresql.ENUM("admin", "member", "viewer", name="user_role", create_type=False),
            nullable=False,
            server_default="member",
        ),
        sa.Column("token", sa.String(128), nullable=False, unique=True),
        sa.Column(
            "status",
            invite_status,
            nullable=False,
            server_default="pending",
        ),
        sa.Column("invited_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("accepted_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
    )
    op.create_index("ix_invitations_email", "invitations", ["email"])
    op.create_index("ix_invitations_status", "invitations", ["status"])


def downgrade() -> None:
    op.drop_index("ix_invitations_status", table_name="invitations")
    op.drop_index("ix_invitations_email", table_name="invitations")
    op.drop_table("invitations")
    postgresql.ENUM(name="invite_status").drop(op.get_bind(), checkfirst=True)
