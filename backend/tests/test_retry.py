"""Unit tests for the retry/backoff helpers."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.net.retry import (
    RetryPolicy,
    RetryingTransport,
    _parse_retry_after,
    _wait_for,
    retry_async,
    should_retry,
)


# ------------------------------------------------------------ policy / util --


def test_policy_defaults() -> None:
    p = RetryPolicy()
    assert p.max_attempts == 3
    assert p.respect_retry_after is True


def test_should_retry_on_transient_status() -> None:
    resp = httpx.Response(429)
    assert should_retry(None, resp) is True
    assert should_retry(None, httpx.Response(503)) is True
    assert should_retry(None, httpx.Response(400)) is False
    assert should_retry(None, httpx.Response(404)) is False


def test_should_retry_on_transient_exception() -> None:
    assert should_retry(httpx.ConnectError("boom"), None) is True
    assert should_retry(httpx.ReadTimeout("slow"), None) is True
    assert should_retry(ValueError("bad"), None) is False


def test_parse_retry_after_reads_seconds() -> None:
    resp = httpx.Response(429, headers={"Retry-After": "5"})
    assert _parse_retry_after(resp) == 5.0
    assert _parse_retry_after(httpx.Response(429)) is None
    # Non-numeric (HTTP-date form) returns None
    assert _parse_retry_after(httpx.Response(429, headers={"Retry-After": "Wed"})) is None


def test_wait_for_honours_retry_after() -> None:
    p = RetryPolicy(jitter=0.0, initial_wait=1.0)
    resp = httpx.Response(429, headers={"Retry-After": "3"})
    assert _wait_for(0, p, resp) == 3.0


def test_wait_for_exponential_without_retry_after() -> None:
    p = RetryPolicy(jitter=0.0, initial_wait=1.0, multiplier=2.0, max_wait=8.0)
    assert _wait_for(0, p, None) == 1.0
    assert _wait_for(1, p, None) == 2.0
    assert _wait_for(2, p, None) == 4.0
    # Cap
    assert _wait_for(10, p, None) == 8.0


# ----------------------------------------------------------- retry_async --


@pytest.mark.asyncio
async def test_retry_async_succeeds_on_first_try() -> None:
    calls = 0
    async def fn() -> str:
        nonlocal calls
        calls += 1
        return "ok"
    result = await retry_async(fn, policy=RetryPolicy(jitter=0.0, initial_wait=0.01))
    assert result == "ok"
    assert calls == 1


@pytest.mark.asyncio
async def test_retry_async_retries_on_transient_error() -> None:
    attempts = 0
    async def fn() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 2:
            raise httpx.ConnectError("boom")
        return "ok"
    result = await retry_async(fn, policy=RetryPolicy(jitter=0.0, initial_wait=0.01))
    assert result == "ok"
    assert attempts == 2


@pytest.mark.asyncio
async def test_retry_async_does_not_retry_4xx_exceptions() -> None:
    async def fn() -> str:
        raise ValueError("client error")
    with pytest.raises(ValueError):
        await retry_async(fn, policy=RetryPolicy(jitter=0.0, initial_wait=0.01))


@pytest.mark.asyncio
async def test_retry_async_bails_after_max_attempts() -> None:
    attempts = 0
    async def fn() -> str:
        nonlocal attempts
        attempts += 1
        raise httpx.ConnectError("still down")
    with pytest.raises(httpx.ConnectError):
        await retry_async(fn, policy=RetryPolicy(max_attempts=3, jitter=0.0, initial_wait=0.01))
    assert attempts == 3


# ----------------------------------------------------- transport smoke --


class _Counter(httpx.AsyncBaseTransport):
    """A stub transport that returns a scripted sequence of responses."""
    def __init__(self, script: list[httpx.Response]) -> None:
        self._script = list(script)
        self.calls = 0
    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if not self._script:
            raise httpx.ConnectError("script exhausted")
        return self._script.pop(0)


@pytest.mark.asyncio
async def test_transport_retries_on_429_then_succeeds() -> None:
    counter = _Counter([httpx.Response(429, headers={"Retry-After": "0"}), httpx.Response(200, text="ok")])
    async with httpx.AsyncClient(
        transport=RetryingTransport(counter, policy=RetryPolicy(jitter=0.0, initial_wait=0.01)),
        base_url="http://t",
    ) as client:
        resp = await client.get("/ping")
    assert resp.status_code == 200
    assert counter.calls == 2


@pytest.mark.asyncio
async def test_transport_passes_through_client_errors() -> None:
    counter = _Counter([httpx.Response(400, text="bad")])
    async with httpx.AsyncClient(
        transport=RetryingTransport(counter, policy=RetryPolicy(jitter=0.0, initial_wait=0.01)),
        base_url="http://t",
    ) as client:
        resp = await client.get("/ping")
    assert resp.status_code == 400
    assert counter.calls == 1
