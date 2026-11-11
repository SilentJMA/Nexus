"""Prometheus metric definitions + the ``/metrics`` route.

Nine metrics, all prefixed ``nexus_``. Chosen deliberately to match the
call sites the wayfinder-#118 load test cares about — no auto-instrumentation
firehose. Cardinality kept low: only labels that discriminate real
performance stories (retriever stage, LLM provider, cache layer, DB pool
state), never things like route + method + status that produce hundreds of
series.

Call sites import metrics directly:

    from app.observability import query_duration
    with query_duration.labels(stage="search", cached="false").time():
        ...

The ``/metrics`` handler at ``prometheus_router`` samples the DB pool on
each scrape so the gauge is fresh without needing a background job.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

logger = logging.getLogger(__name__)

# One shared registry — importable and testable.
REGISTRY = CollectorRegistry()

# ---------------------------------------------------------------------------
# Query path
# ---------------------------------------------------------------------------

query_duration = Histogram(
    "nexus_query_duration_seconds",
    "Latency of a /api/query pipeline stage",
    labelnames=("stage", "cached"),
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 20.0),
    registry=REGISTRY,
)

query_errors = Counter(
    "nexus_query_errors_total",
    "Query errors classified by kind (matches classify_query_error output)",
    labelnames=("kind",),
    registry=REGISTRY,
)

# ---------------------------------------------------------------------------
# Answer quality + guardrails
# ---------------------------------------------------------------------------

eval_score = Histogram(
    "nexus_eval_score",
    "Per-answer evaluation scores (0-1), by metric",
    labelnames=("metric",),
    buckets=(0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0),
    registry=REGISTRY,
)

audit_sink_dropped = Counter(
    "nexus_audit_sink_dropped_total",
    "Audit events dropped because the export sink could not keep up",
    registry=REGISTRY,
)

guardrail_events = Counter(
    "nexus_guardrail_events_total",
    "Guardrail findings, by stage / rule / action",
    labelnames=("stage", "rule", "action"),
    registry=REGISTRY,
)

# ---------------------------------------------------------------------------
# LLM providers
# ---------------------------------------------------------------------------

llm_latency = Histogram(
    "nexus_llm_latency_seconds",
    "Time spent in an LLM provider call, per capability",
    labelnames=("provider", "capability"),
    buckets=(0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0),
    registry=REGISTRY,
)

llm_tokens = Counter(
    "nexus_llm_tokens_total",
    "Cumulative token counts recorded by app.cache.record_usage",
    labelnames=("provider", "model", "kind"),  # kind: input|output|cache_read|cache_write
    registry=REGISTRY,
)

# ---------------------------------------------------------------------------
# Cache layers
# ---------------------------------------------------------------------------

cache_hits = Counter(
    "nexus_cache_hits_total",
    "Cache hits per layer",
    labelnames=("cache",),  # embed|rerank|answer|synthesis
    registry=REGISTRY,
)

cache_misses = Counter(
    "nexus_cache_misses_total",
    "Cache misses per layer",
    labelnames=("cache",),
    registry=REGISTRY,
)

# ---------------------------------------------------------------------------
# Database pool (sampled on scrape)
# ---------------------------------------------------------------------------

db_pool_connections = Gauge(
    "nexus_db_pool_connections",
    "Async engine connection pool state, sampled on scrape",
    labelnames=("state",),  # checked_out|available
    registry=REGISTRY,
)

# ---------------------------------------------------------------------------
# Sync scheduler
# ---------------------------------------------------------------------------

active_syncs = Gauge(
    "nexus_active_syncs",
    "Sources currently syncing, by type",
    labelnames=("source_type",),
    registry=REGISTRY,
)

sync_errors = Counter(
    "nexus_sync_errors_total",
    "Failed sync attempts, by source type",
    labelnames=("source_type",),
    registry=REGISTRY,
)

# ---------------------------------------------------------------------------
# Graph community rebuild
# ---------------------------------------------------------------------------

community_rebuild_in_progress = Gauge(
    "nexus_community_rebuild_in_progress",
    "1 while a community rebuild is running, 0 otherwise",
    registry=REGISTRY,
)


# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------

prometheus_router = APIRouter()


@prometheus_router.get("/metrics", include_in_schema=False)
async def metrics(request: Request) -> Response:
    """Prometheus scrape endpoint.

    Samples the DB pool gauge on every scrape so the dashboard sees fresh
    numbers without a background sampler. The scrape frequency (~15s
    typical) is well under the pool's dynamic range.
    """
    _sample_db_pool(request.app)
    return Response(
        content=generate_latest(REGISTRY),
        media_type=CONTENT_TYPE_LATEST,
    )


def _sample_db_pool(app: Any) -> None:
    engine = getattr(app.state, "engine", None)
    if engine is None:
        return
    try:
        pool = engine.pool
        checked_out = pool.checkedout()
        # SQLAlchemy's AsyncAdaptedQueuePool exposes .size() (configured
        # pool_size) and .checkedin() (currently idle) — "available" is the
        # difference plus any un-used overflow slots.
        available = pool.checkedin()
        db_pool_connections.labels(state="checked_out").set(checked_out)
        db_pool_connections.labels(state="available").set(available)
    except Exception:
        logger.debug("db pool sample failed", exc_info=True)
