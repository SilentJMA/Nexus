"""Let a user be erased: relax the foreign keys that pinned their rows.

Revision ID: 016
Revises: 015

- ``audit_log.user_id`` becomes nullable, ON DELETE SET NULL (the entry stays,
  the actor does not).
- ``projects.created_by`` becomes nullable, ON DELETE SET NULL (the project
  outlives its creator).
- ``conversations.user_id`` gets ON DELETE CASCADE.

Constraint names differ between databases created by different versions, so
the existing foreign keys are looked up rather than assumed. Safe to run on a
database with data, and safe to run twice.
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import text

revision = "016"
down_revision = "015"
branch_labels = None
depends_on = None

_RULES = (
    # table, column, on delete, nullable
    ("audit_log", "user_id", "SET NULL", True),
    ("projects", "created_by", "SET NULL", True),
    ("conversations", "user_id", "CASCADE", False),
)

_FIND_FKS = text(
    """
    SELECT c.conname
    FROM pg_constraint c
    JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey)
    WHERE c.contype = 'f'
      AND c.conrelid = to_regclass(:tbl)
      AND c.confrelid = to_regclass('users')
      AND a.attname = :col
    """
)


def _retarget(table: str, column: str, on_delete: str, nullable: bool) -> None:
    bind = op.get_bind()
    if bind.execute(text("SELECT to_regclass(:t)"), {"t": table}).scalar() is None:
        return
    for (name,) in bind.execute(_FIND_FKS, {"tbl": table, "col": column}).fetchall():
        op.execute(f'ALTER TABLE {table} DROP CONSTRAINT "{name}"')
    if nullable:
        op.execute(f"ALTER TABLE {table} ALTER COLUMN {column} DROP NOT NULL")
    op.execute(
        f"ALTER TABLE {table} ADD CONSTRAINT {table}_{column}_fkey "
        f"FOREIGN KEY ({column}) REFERENCES users (id) ON DELETE {on_delete}"
    )


def upgrade() -> None:
    for rule in _RULES:
        _retarget(*rule)


def downgrade() -> None:
    # Putting NOT NULL back would fail as soon as one user has been erased, and
    # the relaxed rules are harmless under the previous code. Leave them.
    pass
