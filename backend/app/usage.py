"""Per-request LLM-usage accumulator + durable persistence.

Two seams:

1. **``request_usage_ctx``** — a ``contextvars.ContextVar`` scoped per asyncio
   task. Each provider call appends an entry via ``record_call``; the query
   handler reads the accumulator at the end and posts the exact totals to
   ``track_token_usage`` (rate-limit / budget) + persists a ``TokenUsage``
   row (durability + admin cost dashboard).
2. **``TokenUsage`` writes** — fire-and-forget async task using the shared
   session factory. A failed write logs but never blocks the query response.

The accumulator is scoped by ``ContextVar`` so concurrent requests don't see
each other's entries — every asyncio task gets its own copy.
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)


@dataclass
class UsageEntry:
    """One LLM call's token totals + derived $-cost."""

    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int = 0
    cache_write: int = 0
    cost_usd: float = 0.0


@dataclass
class UsageAccumulator:
    """A per-request bucket of LLM calls.

    Started fresh at the top of a query handler via ``begin()``; every
    provider's ``record_usage`` call flows into ``record_call`` which
    appends here. The handler reads ``total_tokens`` and ``total_cost_usd``
    at the end.
    """

    entries: list[UsageEntry] = field(default_factory=list)

    @property
    def total_tokens(self) -> int:
        return sum(
            e.input_tokens + e.output_tokens + e.cache_read + e.cache_write
            for e in self.entries
        )

    @property
    def total_cost_usd(self) -> float:
        return sum(e.cost_usd for e in self.entries)


_ctx: contextvars.ContextVar[UsageAccumulator | None] = contextvars.ContextVar(
    "nexus_usage_accumulator", default=None,
)


def begin() -> UsageAccumulator:
    """Start a fresh accumulator for the current asyncio task."""
    acc = UsageAccumulator()
    _ctx.set(acc)
    return acc


def current() -> UsageAccumulator | None:
    """Return the accumulator for this task, or None if outside a tracked scope."""
    return _ctx.get()


def record_call(
    provider: str,
    model: str,
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_read: int = 0,
    cache_write: int = 0,
) -> None:
    """Append one LLM call's totals to the current-task accumulator.

    Calls made outside a tracked request (sync jobs, enrichment, graph
    rebuilds) go to a shared background buffer that ``flush_background``
    writes to ``token_usage``, so they still count toward the daily ceiling.
    """
    acc = _ctx.get()

    from app.pricing import cost_usd
    entry = UsageEntry(
        provider=provider,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read=cache_read,
        cache_write=cache_write,
        cost_usd=cost_usd(
            provider, model,
            input_tokens=input_tokens, output_tokens=output_tokens,
            cache_read=cache_read, cache_write=cache_write,
        ),
    )
    if acc is None:
        _background.append(entry)
        return
    acc.entries.append(entry)


_background: list[UsageEntry] = []


def flush_background(session_factory: Any) -> None:
    """Persist (unattributed) LLM usage recorded outside any request."""
    if not _background:
        return
    entries = list(_background)
    _background.clear()
    persist_in_background(session_factory, user_id=None, entries=entries)


# ---------------------------------------------------------------------------
# Persistence — fire-and-forget async writes to the token_usage table.
# ---------------------------------------------------------------------------

async def persist(
    session_factory: Any,
    *,
    user_id: UUID | str | None,
    entries: list[UsageEntry],
) -> None:
    """Insert one row per accumulated LLM call into ``token_usage``.

    Called from a background task at the end of a request. Failures are
    logged, never re-raised, so a broken persistence path never fails a
    query that already succeeded.
    """
    if not entries:
        return

    try:
        from app.models.schema import TokenUsage
    except Exception:
        logger.debug("TokenUsage model not available — usage persistence skipped")
        return

    try:
        async with session_factory() as db:
            now = datetime.now(timezone.utc)
            for e in entries:
                db.add(TokenUsage(
                    user_id=user_id,
                    provider=e.provider,
                    model=e.model,
                    input_tokens=e.input_tokens,
                    output_tokens=e.output_tokens,
                    cache_read=e.cache_read,
                    cache_write=e.cache_write,
                    cost_usd=e.cost_usd,
                    occurred_at=now,
                ))
            await db.commit()
    except Exception:
        logger.warning("Failed to persist token_usage rows", exc_info=True)


def persist_in_background(
    session_factory: Any,
    *,
    user_id: UUID | str | None,
    entries: list[UsageEntry],
) -> None:
    """Schedule ``persist`` on the event loop and return immediately."""
    if not entries:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    loop.create_task(persist(session_factory, user_id=user_id, entries=list(entries)))
