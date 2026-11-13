"""Retention: delete what has outlived its configured lifetime.

Interface: ``await purge(session, settings) -> dict[str, int]`` — one pass over
every table with a retention setting, returning rows removed per table. The
caller commits. ``retention_loop(app)`` runs it hourly and logs the counts
(numbers only, never content).

A setting of 0 means "keep" for the tables where that was already the rule
(token usage, evaluations, guardrail events) and for conversations.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

_OLDER = "< NOW() - make_interval(days => :d)"


async def _delete(session: AsyncSession, sql: str, days: int) -> int:
    return int((await session.execute(text(sql), {"d": int(days)})).rowcount or 0)


async def purge(session: AsyncSession, settings: Any) -> dict[str, int]:
    app = settings.app
    counts: dict[str, int] = {}

    # The audit trail is a hash chain. Before removing old entries, record the
    # newest one that is about to go, so verification can start after it.
    newest_doomed = (await session.execute(
        text(
            "SELECT max(seq) FROM audit_log WHERE seq IS NOT NULL AND ("
            "(action = 'query' AND created_at < NOW() - make_interval(days => :q)) OR "
            "(action <> 'query' AND created_at < NOW() - make_interval(days => :o)))"
        ),
        {"q": int(app.query_log_retention_days), "o": int(app.audit_log_retention_days)},
    )).scalar_one_or_none()
    if newest_doomed is not None:
        from app import audit_chain
        await audit_chain.checkpoint(session, int(newest_doomed))

    counts["audit_log_queries"] = await _delete(
        session, f"DELETE FROM audit_log WHERE action = 'query' AND created_at {_OLDER}",
        app.query_log_retention_days,
    )
    counts["audit_log_other"] = await _delete(
        session, f"DELETE FROM audit_log WHERE action <> 'query' AND created_at {_OLDER}",
        app.audit_log_retention_days,
    )

    usage_days = int(getattr(getattr(settings, "cost_caps", None), "usage_retention_days", 0) or 0)
    if usage_days > 0:
        counts["token_usage"] = await _delete(
            session, f"DELETE FROM token_usage WHERE occurred_at {_OLDER}", usage_days,
        )

    # Conversations untouched for longer than the limit go, with their messages
    # (cascade) and the evaluations of their answers (which hold the same text).
    conversation_days = int(getattr(app, "conversation_retention_days", 0) or 0)
    if conversation_days > 0:
        stale = f"SELECT id FROM conversations WHERE updated_at {_OLDER}"
        counts["conversation_evaluations"] = await _delete(
            session, f"DELETE FROM query_evaluations WHERE conversation_id IN ({stale})", conversation_days,
        )
        counts["conversations"] = await _delete(
            session, f"DELETE FROM conversations WHERE updated_at {_OLDER}", conversation_days,
        )

    memory_days = int(getattr(getattr(settings, "memory", None), "retention_days", 0) or 0)
    if memory_days > 0:
        counts["user_memories"] = await _delete(
            session, f"DELETE FROM user_memories WHERE created_at {_OLDER}", memory_days,
        )

    for table, block in (("query_evaluations", "evals"), ("guardrail_events", "guardrails")):
        days = int(getattr(getattr(settings, block, None), "retention_days", 0) or 0)
        if days > 0:
            counts[table] = await _delete(session, f"DELETE FROM {table} WHERE created_at {_OLDER}", days)

    from app import erasure_ledger
    counts["erasure_ledger"] = await erasure_ledger.prune(session, settings)

    from app.repositories.sessions import SessionsRepository
    counts["sessions"] = await SessionsRepository(session).purge_expired(
        idle_minutes=settings.auth.session_idle_minutes,
    )
    return counts


async def retention_loop(app: Any) -> None:
    """Run ``purge`` once an hour for as long as the app is up."""
    while True:
        try:
            async with app.state.session_factory() as session:
                counts = await purge(session, app.state.settings)
                await session.commit()
            logger.info(
                "Retention pass removed: %s",
                ", ".join(f"{table}={n}" for table, n in counts.items()) or "nothing",
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Retention cleanup failed")
        await asyncio.sleep(3600)
