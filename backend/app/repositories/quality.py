"""Quality repository — read side of the admin Quality console.

Rollups over ``query_evaluations`` and ``guardrail_events``. Pure reads: no
flush, no commit.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def _r(value: Any, digits: int = 3) -> float | None:
    return round(float(value), digits) if value is not None else None


class QualityRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def summary(self, days: int) -> dict[str, Any]:
        row = (await self._db.execute(
            text(
                """
                SELECT COUNT(*)                                             AS total,
                       COUNT(*) FILTER (WHERE abstained)                    AS abstained,
                       COUNT(*) FILTER (WHERE cached)                       AS cached,
                       COUNT(*) FILTER (WHERE judge_status = 'done')        AS judged,
                       COUNT(*) FILTER (WHERE judge_status = 'failed')      AS judge_failed,
                       COUNT(*) FILTER (WHERE feedback = 1)                 AS thumbs_up,
                       COUNT(*) FILTER (WHERE feedback = -1)                AS thumbs_down,
                       COUNT(*) FILTER (WHERE flags ? 'low_score'
                                           OR flags ? 'low_groundedness'
                                           OR flags ? 'negative_feedback') AS needs_review,
                       AVG(overall)            AS overall,
                       AVG(groundedness)       AS groundedness,
                       AVG(relevance)          AS relevance,
                       AVG(citation_coverage)  AS citation_coverage,
                       AVG(citation_validity)  AS citation_validity,
                       AVG(latency_ms)         AS latency_ms
                FROM query_evaluations
                WHERE created_at >= NOW() - make_interval(days => :d)
                """
            ),
            {"d": days},
        )).one()
        total = int(row.total or 0)
        return {
            "total": total,
            "answered": total - int(row.abstained or 0),
            "answer_rate": _r((total - int(row.abstained or 0)) / total) if total else None,
            "cached": int(row.cached or 0),
            "judged": int(row.judged or 0),
            "judge_failed": int(row.judge_failed or 0),
            "thumbs_up": int(row.thumbs_up or 0),
            "thumbs_down": int(row.thumbs_down or 0),
            "needs_review": int(row.needs_review or 0),
            "avg": {
                "overall": _r(row.overall),
                "groundedness": _r(row.groundedness),
                "relevance": _r(row.relevance),
                "citation_coverage": _r(row.citation_coverage),
                "citation_validity": _r(row.citation_validity),
            },
            "avg_latency_ms": int(row.latency_ms) if row.latency_ms is not None else None,
        }

    async def daily(self, days: int) -> list[dict[str, Any]]:
        rows = (await self._db.execute(
            text(
                """
                SELECT DATE(created_at) AS day,
                       COUNT(*)                          AS total,
                       COUNT(*) FILTER (WHERE abstained) AS abstained,
                       AVG(overall)                      AS overall,
                       AVG(groundedness)                 AS groundedness
                FROM query_evaluations
                WHERE created_at >= NOW() - make_interval(days => :d)
                GROUP BY DATE(created_at)
                ORDER BY day
                """
            ),
            {"d": days},
        )).all()
        return [
            {
                "date": r.day.isoformat(),
                "total": int(r.total),
                "abstained": int(r.abstained),
                "overall": _r(r.overall),
                "groundedness": _r(r.groundedness),
            }
            for r in rows
        ]

    async def flag_counts(self, days: int) -> list[dict[str, Any]]:
        rows = (await self._db.execute(
            text(
                """
                SELECT flag, COUNT(*) AS count
                FROM query_evaluations, jsonb_array_elements_text(flags) AS flag
                WHERE created_at >= NOW() - make_interval(days => :d)
                GROUP BY flag
                ORDER BY count DESC
                """
            ),
            {"d": days},
        )).all()
        return [{"flag": r.flag, "count": int(r.count)} for r in rows]

    async def unanswered(self, days: int, limit: int = 10) -> list[dict[str, Any]]:
        """Questions the knowledge base could not answer — the content gaps."""
        rows = (await self._db.execute(
            text(
                """
                SELECT LOWER(TRIM(query)) AS q, COUNT(*) AS count, MAX(created_at) AS last_asked
                FROM query_evaluations
                WHERE abstained AND query IS NOT NULL
                  AND created_at >= NOW() - make_interval(days => :d)
                GROUP BY LOWER(TRIM(query))
                ORDER BY count DESC, last_asked DESC
                LIMIT :n
                """
            ),
            {"d": days, "n": limit},
        )).all()
        return [
            {"query": r.q, "count": int(r.count), "last_asked": r.last_asked.isoformat()}
            for r in rows
        ]

    async def guardrail_counts(self, days: int) -> list[dict[str, Any]]:
        rows = (await self._db.execute(
            text(
                """
                SELECT stage, rule, action, COUNT(*) AS count
                FROM guardrail_events
                WHERE created_at >= NOW() - make_interval(days => :d)
                GROUP BY stage, rule, action
                ORDER BY count DESC
                """
            ),
            {"d": days},
        )).all()
        return [
            {"stage": r.stage, "rule": r.rule, "action": r.action, "count": int(r.count)}
            for r in rows
        ]

    async def list_evaluations(
        self,
        *,
        days: int,
        flag: str | None = None,
        feedback: int | None = None,
        only_review: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        where = ["e.created_at >= NOW() - make_interval(days => :d)"]
        params: dict[str, Any] = {"d": days, "n": limit, "o": offset}
        if flag:
            where.append("e.flags ? :flag")
            params["flag"] = flag
        if feedback in (1, -1):
            where.append("e.feedback = :fb")
            params["fb"] = feedback
        if only_review:
            where.append(
                "(e.flags ? 'low_score' OR e.flags ? 'low_groundedness' OR e.flags ? 'negative_feedback')"
            )
        rows = (await self._db.execute(
            text(
                f"""
                SELECT e.*, u.email AS user_email
                FROM query_evaluations e
                LEFT JOIN users u ON u.id = e.user_id
                WHERE {' AND '.join(where)}
                ORDER BY e.created_at DESC
                LIMIT :n OFFSET :o
                """
            ),
            params,
        )).mappings().all()
        return [
            {
                "id": str(r["id"]),
                "created_at": r["created_at"].isoformat(),
                "user_id": r["user_id"],
                "user_email": r["user_email"],
                "conversation_id": str(r["conversation_id"]) if r["conversation_id"] else None,
                "query": r["query"],
                "answer": r["answer"],
                "overall": _r(r["overall"]),
                "groundedness": _r(r["groundedness"]),
                "relevance": _r(r["relevance"]),
                "citation_coverage": _r(r["citation_coverage"]),
                "citation_validity": _r(r["citation_validity"]),
                "evidence_count": r["evidence_count"],
                "evidence_used": r["evidence_used"],
                "abstained": r["abstained"],
                "cached": r["cached"],
                "flags": list(r["flags"] or []),
                "judge_status": r["judge_status"],
                "judge_model": r["judge_model"],
                "judge_rationale": r["judge_rationale"],
                "unsupported_claims": list(r["unsupported_claims"] or []),
                "latency_ms": r["latency_ms"],
                "feedback": r["feedback"],
                "feedback_comment": r["feedback_comment"],
            }
            for r in rows
        ]

    async def list_guardrail_events(
        self, *, days: int, limit: int = 50, offset: int = 0,
    ) -> list[dict[str, Any]]:
        rows = (await self._db.execute(
            text(
                """
                SELECT g.id, g.created_at, g.stage, g.rule, g.action, g.detail,
                       g.query_preview, g.evaluation_id, g.user_id, u.email AS user_email
                FROM guardrail_events g
                LEFT JOIN users u ON u.id = g.user_id
                WHERE g.created_at >= NOW() - make_interval(days => :d)
                ORDER BY g.created_at DESC
                LIMIT :n OFFSET :o
                """
            ),
            {"d": days, "n": limit, "o": offset},
        )).all()
        return [
            {
                "id": int(r.id),
                "created_at": r.created_at.isoformat(),
                "stage": r.stage,
                "rule": r.rule,
                "action": r.action,
                "detail": r.detail,
                "query_preview": r.query_preview,
                "evaluation_id": str(r.evaluation_id) if r.evaluation_id else None,
                "user_id": r.user_id,
                "user_email": r.user_email,
            }
            for r in rows
        ]
