"""Answer evaluations + guardrail events.

Revision ID: 014
Revises: 013

``query_evaluations`` — one row per answered query: heuristic scores computed
inline, LLM-judge scores filled in by a background task, optional user
feedback. ``guardrail_events`` — one row per guardrail finding. Both feed the
admin Quality console.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "014"
down_revision = "013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Applied unattended at startup, so it must be safe to meet a database
    # where these tables already exist (an install made from a pre-release
    # build that numbered this revision differently).
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "query_evaluations" not in existing:
        _create_query_evaluations()
    if "guardrail_events" not in existing:
        _create_guardrail_events()


def _create_query_evaluations() -> None:
    op.create_table(
        "query_evaluations",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column(
            "conversation_id", UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column(
            "message_id", UUID(as_uuid=True),
            sa.ForeignKey("conversation_messages.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column("project_ids", JSONB, nullable=False, server_default="[]"),
        sa.Column("query", sa.Text, nullable=True),
        sa.Column("answer", sa.Text, nullable=True),
        sa.Column("citation_coverage", sa.Float, nullable=True),
        sa.Column("citation_validity", sa.Float, nullable=True),
        sa.Column("groundedness", sa.Float, nullable=True),
        sa.Column("relevance", sa.Float, nullable=True),
        sa.Column("overall", sa.Float, nullable=True),
        sa.Column("evidence_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("evidence_used", sa.Integer, nullable=False, server_default="0"),
        sa.Column("top_evidence_score", sa.Float, nullable=True),
        sa.Column("abstained", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("cached", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("flags", JSONB, nullable=False, server_default="[]"),
        sa.Column("judge_status", sa.String(16), nullable=False, server_default="skipped"),
        sa.Column("judge_model", sa.String(256), nullable=False, server_default=""),
        sa.Column("judge_rationale", sa.Text, nullable=False, server_default=""),
        sa.Column("unsupported_claims", JSONB, nullable=False, server_default="[]"),
        sa.Column("latency_ms", sa.Integer, nullable=True),
        sa.Column("feedback", sa.SmallInteger, nullable=True),
        sa.Column("feedback_comment", sa.Text, nullable=True),
        sa.Column("feedback_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_query_evaluations_created_at", "query_evaluations", ["created_at"])
    op.create_index("ix_query_evaluations_user_id", "query_evaluations", ["user_id"])
    op.create_index("ix_query_evaluations_message_id", "query_evaluations", ["message_id"])
    op.create_index("ix_query_evaluations_overall", "query_evaluations", ["overall"])


def _create_guardrail_events() -> None:
    op.create_table(
        "guardrail_events",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column(
            "evaluation_id", UUID(as_uuid=True),
            sa.ForeignKey("query_evaluations.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column("stage", sa.String(16), nullable=False),
        sa.Column("rule", sa.String(64), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("detail", sa.String(512), nullable=False, server_default=""),
        sa.Column("query_preview", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_guardrail_events_created_at", "guardrail_events", ["created_at"])
    op.create_index("ix_guardrail_events_rule", "guardrail_events", ["rule"])


def downgrade() -> None:
    op.drop_index("ix_guardrail_events_rule", table_name="guardrail_events")
    op.drop_index("ix_guardrail_events_created_at", table_name="guardrail_events")
    op.drop_table("guardrail_events")
    op.drop_index("ix_query_evaluations_overall", table_name="query_evaluations")
    op.drop_index("ix_query_evaluations_message_id", table_name="query_evaluations")
    op.drop_index("ix_query_evaluations_user_id", table_name="query_evaluations")
    op.drop_index("ix_query_evaluations_created_at", table_name="query_evaluations")
    op.drop_table("query_evaluations")
