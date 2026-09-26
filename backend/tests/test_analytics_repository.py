"""Unit tests for the Analytics repository.

Exercise the audit-log rollups (volume by day, top queries, totals, and the
window filter) and the per-source document-usage fan-out directly through
``AnalyticsRepository``. No FastAPI, no HTTP. Rolled back per test.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import AuditLog, DataSource, SlackEmbedding, CodeEmbedding, SourceType, User, UserRole
from app.repositories.analytics import AnalyticsRepository

# Sized from the model: the column dimension follows config (providers.embedding_dim).
_ZERO_VEC = [0.0] * SlackEmbedding.__table__.c.embedding.type.dim


async def _clean(db: AsyncSession) -> None:
    for tbl in ("audit_log", "slack_embeddings", "code_embeddings", "wiki_embeddings",
                "custom_embeddings", "data_sources", "users"):
        await db.execute(text(f"DELETE FROM {tbl}"))
    await db.flush()


async def _user(db: AsyncSession) -> User:
    u = User(email=f"{uuid.uuid4().hex}@ex.com", name="U", role=UserRole.admin)
    db.add(u)
    await db.flush()
    return u


async def _query_row(db: AsyncSession, user_id, q: str, when: datetime) -> None:
    db.add(AuditLog(user_id=user_id, action="query", resource="query", details={"query": q}, created_at=when))
    await db.flush()


# --- totals & window -------------------------------------------------------


async def test_total_queries_respects_window_and_action(db: AsyncSession) -> None:
    await _clean(db)
    u = await _user(db)
    now = datetime.now(timezone.utc)
    await _query_row(db, u.id, "a", now - timedelta(days=1))
    await _query_row(db, u.id, "b", now - timedelta(days=2))
    await _query_row(db, u.id, "c", now - timedelta(days=40))  # outside 30d
    # a non-query action must not count
    db.add(AuditLog(user_id=u.id, action="create_source", resource="x", details={}, created_at=now))
    await db.flush()

    assert await AnalyticsRepository(db).total_queries(30) == 2


async def test_query_volume_buckets_by_day(db: AsyncSession) -> None:
    await _clean(db)
    u = await _user(db)
    now = datetime.now(timezone.utc)
    d1 = now - timedelta(days=1)
    d2 = now - timedelta(days=2)
    await _query_row(db, u.id, "x", d1)
    await _query_row(db, u.id, "y", d1)
    await _query_row(db, u.id, "z", d2)

    volume = await AnalyticsRepository(db).query_volume(30)
    by_date = {row["date"]: row["count"] for row in volume}
    assert by_date[d1.date().isoformat()] == 2
    assert by_date[d2.date().isoformat()] == 1


async def test_top_queries_ranked_desc(db: AsyncSession) -> None:
    await _clean(db)
    u = await _user(db)
    now = datetime.now(timezone.utc)
    for _ in range(3):
        await _query_row(db, u.id, "popular", now - timedelta(hours=1))
    await _query_row(db, u.id, "rare", now - timedelta(hours=1))

    top = await AnalyticsRepository(db).top_queries(30)
    assert top[0] == {"query": "popular", "count": 3}
    assert {"query": "rare", "count": 1} in top


# --- source usage ----------------------------------------------------------


async def test_source_usage_sums_across_tables(db: AsyncSession) -> None:
    await _clean(db)
    source = DataSource(name="Repo", type=SourceType.code, config={})
    db.add(source)
    await db.flush()
    db.add(SlackEmbedding(source_id=source.id, source_ref="r", embedding=_ZERO_VEC, content="c"))
    db.add(CodeEmbedding(source_id=source.id, source_ref="r1", embedding=_ZERO_VEC, content="c"))
    db.add(CodeEmbedding(source_id=source.id, source_ref="r2", embedding=_ZERO_VEC, content="c"))
    await db.flush()

    usage = await AnalyticsRepository(db).source_usage()
    counts = sorted(u["document_count"] for u in usage if u["source_name"] == "Repo")
    assert counts == [1, 2]  # one slack doc, two code docs
    assert {u["source_type"] for u in usage if u["source_name"] == "Repo"} == {"code"}


async def test_source_usage_empty(db: AsyncSession) -> None:
    await _clean(db)
    assert await AnalyticsRepository(db).source_usage() == []
