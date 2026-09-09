"""Add content_hash column, unique constraint, and CASCADE FK for deduplication.

Revision ID: 008
Revises: 007
"""

from alembic import op
import sqlalchemy as sa

revision = "008"
down_revision = "007"
branch_labels = None
depends_on = None

TABLES = ["slack_embeddings", "code_embeddings", "wiki_embeddings", "custom_embeddings"]


def upgrade() -> None:
    for tbl in TABLES:
        op.add_column(tbl, sa.Column("content_hash", sa.String(64), nullable=True))
        op.create_index(f"ix_{tbl}_source_ref_uniq", tbl, ["source_id", "source_ref"], unique=True)
        op.drop_constraint(f"{tbl}_source_id_fkey", tbl, type_="foreignkey")
        op.create_foreign_key(
            f"{tbl}_source_id_fkey", tbl, "data_sources",
            ["source_id"], ["id"], ondelete="CASCADE",
        )


def downgrade() -> None:
    for tbl in TABLES:
        op.drop_constraint(f"{tbl}_source_id_fkey", tbl, type_="foreignkey")
        op.create_foreign_key(
            f"{tbl}_source_id_fkey", tbl, "data_sources",
            ["source_id"], ["id"],
        )
        op.drop_index(f"ix_{tbl}_source_ref_uniq", table_name=tbl)
        op.drop_column(tbl, "content_hash")
