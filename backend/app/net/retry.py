"""Retry + backoff for LLM provider and connector HTTP calls.

Two seams so callers only pay for retry where it makes sense:

1. **``RetryingTransport``** — an httpx transport wrapper. Every non-streaming
   client that opts in gets retry-with-backoff on 429/5xx transparently. Used
   by every connector and every provider's non-streaming methods (embed,
   models list).
2. **``retry_async(fn, ...)``** — an explicit coroutine wrapper for LLM
   streaming paths where the whole ``async with client.stream(...) as resp``
   block needs to be retried before the first byte is consumed.

Both share the same ``RetryPolicy`` (max 3 attempts, exponential backoff with
jitter, honour ``Retry-After``, retry only the errors classified as transient
in ``should_retry``).

The classification is deliberately narrow:

- **HTTP 408 / 429 / 500 / 502 / 503 / 504** — retry
- **``httpx.ConnectError`` / ``httpx.ReadTimeout`` / ``httpx.RemoteProtocolError``** — retry
- Everything else (4xx client errors, write timeouts, JSON decode errors) —
  propagate immediately.

No circuit breaker — pure retry, then bubble the exception up so the query
orchestrator can classify and surface ``provider_rate_limit``.
"""

from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, TypeVar

import httpx

logger = logging.getLogger(__name__)

T = TypeVar("T")

_RETRY_STATUS_CODES = frozenset({408, 429, 500, 502, 503, 504})
_RETRY_EXCEPTIONS = (
    httpx.ConnectError,
    httpx.ReadTimeout,
    httpx.PoolTimeout,
    httpx.RemoteProtocolError,
    httpx.ConnectTimeout,
)


@dataclass(frozen=True)
class RetryPolicy:
    """Shared knobs for both the transport and the streaming helper."""

    max_attempts: int = 3
    initial_wait: float = 1.0
    max_wait: float = 8.0
    multiplier: float = 2.0
    jitter: float = 0.5  # +/- seconds
    respect_retry_after: bool = True


def default_policy() -> RetryPolicy:
    """The policy every seam uses by default."""
    return RetryPolicy()


def should_retry(exc: BaseException | None, response: httpx.Response | None) -> bool:
    """True if the last attempt should be retried."""
    if exc is not None:
        return isinstance(exc, _RETRY_EXCEPTIONS)
    if response is not None and response.status_code in _RETRY_STATUS_CODES:
        return True
    return False


def _parse_retry_after(response: httpx.Response | None) -> float | None:
    """Read ``Retry-After``. Seconds only — HTTP-date form is uncommon here."""
    if response is None:
        return None
    header = response.headers.get("retry-after")
    if not header:
        return None
    try:
        return float(header.strip())
    except ValueError:
        return None


def _wait_for(attempt: int, policy: RetryPolicy, response: httpx.Response | None) -> float:
    """Compute the sleep between ``attempt`` (0-indexed) and the next one."""
    if policy.respect_retry_after:
        ra = _parse_retry_after(response)
        if ra is not None:
            return max(0.0, min(ra, policy.max_wait * 4))  # cap even a hostile Retry-After

    base = min(policy.initial_wait * (policy.multiplier ** attempt), policy.max_wait)
    if policy.jitter:
        base += random.uniform(-policy.jitter, policy.jitter)
    return max(0.0, base)


async def retry_async(
    fn: Callable[[], Awaitable[T]],
    *,
    policy: RetryPolicy | None = None,
    on_response: Callable[[Any], httpx.Response | None] | None = None,
    context: str = "",
) -> T:
    """Run an async callable with retry-on-transient-failure.

    Suitable for streaming call sites where the whole
    ``async with client.stream(...) as resp: ...`` block reruns on retry.
    The caller is responsible for consuming (or aborting) the response
    inside ``fn``.

    ``on_response`` lets streaming callers signal that a returned value
    encodes an HTTP response we should classify (``should_retry`` checks its
    status code). For non-streaming call sites use ``RetryingTransport``
    instead — it inspects the response directly.
    """
    p = policy or default_policy()
    last_exc: BaseException | None = None
    last_response: httpx.Response | None = None

    for attempt in range(p.max_attempts):
        try:
            result = await fn()
        except _RETRY_EXCEPTIONS as exc:
            last_exc = exc
            last_response = None
        except Exception:
            raise
        else:
            resp = on_response(result) if on_response else None
            if resp is None or resp.status_code not in _RETRY_STATUS_CODES:
                return result
            last_response = resp
            last_exc = None

        if attempt + 1 >= p.max_attempts:
            if last_exc is not None:
                raise last_exc
            return result  # last attempt returned a retryable response — hand it back

        # Close a retryable streaming response before waiting so the pool slot
        # is released. Best-effort — a fully-consumed response is a no-op.
        if last_response is not None:
            try:
                await last_response.aclose()
            except Exception:
                pass

        wait_s = _wait_for(attempt, p, last_response)
        logger.info(
            "retry_async%s attempt %d/%d failed (%s); sleeping %.2fs",
            f" [{context}]" if context else "",
            attempt + 1,
            p.max_attempts,
            _describe(last_exc, last_response),
            wait_s,
        )
        await asyncio.sleep(wait_s)

    if last_exc is not None:
        raise last_exc
    # Fell through with a retryable response and no exception — return it.
    return result  # type: ignore[return-value]


def _describe(exc: BaseException | None, resp: httpx.Response | None) -> str:
    if exc is not None:
        return f"{type(exc).__name__}: {exc}"
    if resp is not None:
        return f"HTTP {resp.status_code}"
    return "unknown"


class RetryingTransport(httpx.AsyncBaseTransport):
    """Wrap an httpx transport and retry transient failures.

    Applied at client construction — non-streaming calls (``client.get``,
    ``client.post``) transparently retry on 429/5xx and connection errors.
    Streaming calls bypass this and use ``retry_async`` explicitly.
    """

    def __init__(
        self,
        wrapped: httpx.AsyncBaseTransport | None = None,
        *,
        policy: RetryPolicy | None = None,
    ) -> None:
        self._wrapped = wrapped or httpx.AsyncHTTPTransport()
        self._policy = policy or default_policy()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        p = self._policy
        last_exc: BaseException | None = None
        last_response: httpx.Response | None = None

        for attempt in range(p.max_attempts):
            try:
                response = await self._wrapped.handle_async_request(request)
            except _RETRY_EXCEPTIONS as exc:
                last_exc = exc
                last_response = None
            except Exception:
                raise
            else:
                if response.status_code not in _RETRY_STATUS_CODES:
                    return response
                last_response = response
                last_exc = None

            if attempt + 1 >= p.max_attempts:
                if last_exc is not None:
                    raise last_exc
                return response  # bubble the last retryable status up

            wait_s = _wait_for(attempt, p, last_response)
            logger.info(
                "RetryingTransport %s %s attempt %d/%d failed (%s); sleeping %.2fs",
                request.method, request.url,
                attempt + 1, p.max_attempts,
                _describe(last_exc, last_response), wait_s,
            )
            # Fully consume/close the retryable response body before retrying so
            # the pool slot is released.
            if last_response is not None:
                try:
                    await last_response.aclose()
                except Exception:
                    pass
            await asyncio.sleep(wait_s)

        # Unreachable — the loop returns or raises.
        if last_exc is not None:
            raise last_exc
        return response  # type: ignore[return-value]

    async def aclose(self) -> None:
        await self._wrapped.aclose()


def make_retrying_client(**kwargs: Any) -> httpx.AsyncClient:
    """Construct an ``httpx.AsyncClient`` with the retrying transport pre-attached.

    Callers pass their normal ``httpx.AsyncClient(...)`` kwargs; the transport
    is wired in unless the caller already supplied one (in which case we
    respect their choice — this makes tests that use ``httpx.MockTransport``
    still work).
    """
    if "transport" not in kwargs:
        kwargs["transport"] = RetryingTransport()
    return httpx.AsyncClient(**kwargs)
