"""Unit tests for the observability baseline — metrics endpoint + JSON logs."""

from __future__ import annotations

import io
import json
import logging
import os

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.observability import (
    active_syncs,
    cache_hits,
    community_rebuild_in_progress,
    llm_tokens,
    prometheus_router,
    query_duration,
    query_errors,
    sync_errors,
)
from app.observability.logs import JsonFormatter, configure_logging


# ------------------------------------------------------------------ metrics --


def _build_app() -> FastAPI:
    app = FastAPI()
    app.include_router(prometheus_router)
    return app


@pytest.mark.asyncio
async def test_metrics_endpoint_serves_prometheus_text() -> None:
    query_duration.labels(stage="full", cached="false").observe(0.42)
    query_errors.labels(kind="provider_rate_limit").inc()

    async with AsyncClient(transport=ASGITransport(app=_build_app()), base_url="http://t") as client:
        resp = await client.get("/metrics")

    assert resp.status_code == 200
    assert "text/plain" in resp.headers["content-type"]
    body = resp.text
    assert "nexus_query_duration_seconds" in body
    assert 'nexus_query_errors_total{kind="provider_rate_limit"}' in body


@pytest.mark.asyncio
async def test_all_baseline_metrics_registered() -> None:
    """Every metric named in the ticket body is exported."""
    llm_tokens.labels(provider="anthropic", model="haiku", kind="input").inc(10)
    cache_hits.labels(cache="embed").inc()
    active_syncs.labels(source_type="slack").inc()
    sync_errors.labels(source_type="wiki").inc()
    community_rebuild_in_progress.set(1)

    async with AsyncClient(transport=ASGITransport(app=_build_app()), base_url="http://t") as client:
        body = (await client.get("/metrics")).text

    for name in (
        "nexus_query_duration_seconds",
        "nexus_query_errors_total",
        "nexus_llm_latency_seconds",
        "nexus_llm_tokens_total",
        "nexus_cache_hits_total",
        "nexus_cache_misses_total",
        "nexus_db_pool_connections",
        "nexus_active_syncs",
        "nexus_sync_errors_total",
        "nexus_community_rebuild_in_progress",
    ):
        assert name in body, f"missing metric: {name}"


# ------------------------------------------------------------------ logs --


def test_json_formatter_emits_single_line_payload() -> None:
    fmt = JsonFormatter()
    record = logging.LogRecord(
        name="test", level=logging.INFO, pathname=__file__, lineno=1,
        msg="hello %s", args=("world",), exc_info=None,
    )
    record.custom = "value"
    line = fmt.format(record)
    assert "\n" not in line

    parsed = json.loads(line)
    assert parsed["level"] == "INFO"
    assert parsed["msg"] == "hello world"
    assert parsed["logger"] == "test"
    assert parsed["custom"] == "value"
    assert parsed["time"].endswith("Z")


def test_json_formatter_stringifies_non_serialisable_extras() -> None:
    class NotJson:
        def __repr__(self) -> str:
            return "custom-object"

    fmt = JsonFormatter()
    record = logging.LogRecord(
        name="t", level=logging.INFO, pathname=__file__, lineno=1,
        msg="m", args=(), exc_info=None,
    )
    record.obj = NotJson()
    parsed = json.loads(fmt.format(record))
    assert parsed["obj"] == "custom-object"


def test_configure_logging_switches_format(monkeypatch, capsys) -> None:
    monkeypatch.setenv("LOG_FORMAT", "json")
    configure_logging()
    logging.getLogger("t").info("hello", extra={"foo": 1})
    err = capsys.readouterr().err
    line = err.strip().splitlines()[-1]
    parsed = json.loads(line)
    assert parsed["foo"] == 1


def test_configure_logging_defaults_to_text(monkeypatch, capsys) -> None:
    monkeypatch.delenv("LOG_FORMAT", raising=False)
    configure_logging()
    logging.getLogger("t").info("hello")
    err = capsys.readouterr().err
    assert "hello" in err
    # Not JSON — no leading '{'
    assert not err.strip().splitlines()[-1].startswith("{")
