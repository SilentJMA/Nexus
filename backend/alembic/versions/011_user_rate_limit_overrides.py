"""Per-user rate-limit and token-budget overrides on the users table.

Revision ID: 011
Revises: 010

Two nullable integer columns. NULL means "fall back to the role tier from
``config.rate_limits``"; a set value overrides that tier for the row. Admin
UI writes to these; the ratelimit module reads them on each check.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "011"
down_revision = "010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("rate_limit_override", sa.Integer(), nullable=True))
    op.add_column("users", sa.Column("token_budget_override", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "token_budget_override")
    op.drop_column("users", "rate_limit_override")
