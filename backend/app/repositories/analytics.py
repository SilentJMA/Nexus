"""Analytics repository.

A read-only module over the `audit_log` and per-type embedding tables. It hides
the rollup SQL (query volume by day, top queries, totals, and source usage)
behind a small interface, so `get_analytics` becomes a thin adapter and the
last raw `text()` queries leave `routes.py`. These are pure reads: no flush, no
commit.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import (
    CodeEmbedding,
    CustomEmbedding,
    DataSource,
    SlackEmbedding,
    WikiEmbedding,
)

# The four per-type embedding tables share an identical schema.
_EMBEDDING_TABLES = [SlackEmbedding, CodeEmbedding, WikiEmbedding, CustomEmbedding]


class AnalyticsRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def query_volume(self, days: int) -> list[dict[str, Any]]:
        """Query counts bucketed by day over the trailing window."""
        result = await self._db.execute(
            text(
                """
                SELECT DATE(created_at) AS day, COUNT(*) AS count
                FROM audit_log
                WHERE action = 'query'
                  AND created_at >= NOW() - make_interval(days => :days_int)
                GROUP BY DATE(created_at)
                ORDER BY day
                """
            ),
            {"days_int": days},
        )
        return [{"date": row.day.isoformat(), "count": row.count} for row in result.fetchall()]

    async def top_queries(self, days: int) -> list[dict[str, Any]]:
        """The most frequent query strings over the window (top 10)."""
        result = await self._db.execute(
            text(
                """
                SELECT details->>'query' AS query_text, COUNT(*) AS count
                FROM audit_log
                WHERE action = 'query'
                  AND created_at >= NOW() - make_interval(days => :days_int)
                  AND details->>'query' IS NOT NULL
                GROUP BY details->>'query'
                ORDER BY count DESC
                LIMIT 10
                """
            ),
            {"days_int": days},
        )
        return [{"query": row.query_text, "count": row.count} for row in result.fetchall()]

    async def total_queries(self, days: int) -> int:
        result = await self._db.execute(
            text(
                """
                SELECT COUNT(*) FROM audit_log
                WHERE action = 'query'
                  AND created_at >= NOW() - make_interval(days => :days_int)
                """
            ),
            {"days_int": days},
        )
        return result.scalar() or 0

    async def source_usage(self, only_source_ids: set | None = None) -> list[dict[str, Any]]:
        """Document counts per source, summed across the embedding tables.

        ``only_source_ids`` narrows the result to those sources (an empty set
        yields nothing); ``None`` counts every source.
        """
        usage: list[dict[str, Any]] = []
        if only_source_ids is not None and not only_source_ids:
            return usage
        for tbl in _EMBEDDING_TABLES:
            stmt = (
                select(DataSource.name, DataSource.type, func.count(tbl.id).label("doc_count"))
                .join(DataSource, DataSource.id == tbl.source_id)
                .group_by(DataSource.name, DataSource.type)
            )
            if only_source_ids is not None:
                stmt = stmt.where(DataSource.id.in_(only_source_ids))
            result = await self._db.execute(stmt)
            for row in result.fetchall():
                usage.append({
                    "source_name": row.name,
                    "source_type": row.type.value if hasattr(row.type, "value") else str(row.type),
                    "document_count": row.doc_count,
                })
        return usage
