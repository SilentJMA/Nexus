"""Observability — Prometheus metrics + structured JSON logs.

Callers import the individual metric objects from ``app.observability.metrics``
and update them at their hot paths. ``configure_logging()`` from
``app.observability.logs`` is called once at process start.
"""

from app.observability.logs import configure_logging
from app.observability.metrics import (
    active_syncs,
    cache_hits,
    cache_misses,
    community_rebuild_in_progress,
    db_pool_connections,
    eval_score,
    audit_sink_dropped,
    guardrail_events,
    llm_latency,
    llm_tokens,
    prometheus_router,
    query_duration,
    query_errors,
    sync_errors,
)

__all__ = [
    "active_syncs",
    "cache_hits",
    "cache_misses",
    "community_rebuild_in_progress",
    "configure_logging",
    "db_pool_connections",
    "eval_score",
    "audit_sink_dropped",
    "guardrail_events",
    "llm_latency",
    "llm_tokens",
    "prometheus_router",
    "query_duration",
    "query_errors",
    "sync_errors",
]
