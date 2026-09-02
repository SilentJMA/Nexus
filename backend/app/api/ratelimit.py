"""Rate limiting and token budget middleware using Redis sliding window."""

from __future__ import annotations

import logging
import time
from typing import Any

from fastapi import HTTPException, Request
from redis.asyncio import Redis

logger = logging.getLogger(__name__)

DEFAULT_RATE_LIMIT = 100
DEFAULT_WINDOW_SECONDS = 3600
DEFAULT_DAILY_TOKEN_BUDGET = 1_000_000

_redis: Redis | None = None


async def get_redis(request: Request) -> Redis | None:
    """Get or create the Redis connection from app state."""
    global _redis
    if _redis is not None:
        return _redis

    settings = request.app.state.settings
    redis_url = getattr(settings, "redis_url", None) or "redis://localhost:6379/0"
    try:
        _redis = Redis.from_url(redis_url, decode_responses=True)
        await _redis.ping()
        return _redis
    except Exception:
        logger.debug("Redis not available, rate limiting disabled")
        _redis = None
        return None


async def check_rate_limit(
    request: Request,
    user_id: str,
    limit: int = DEFAULT_RATE_LIMIT,
    window: int = DEFAULT_WINDOW_SECONDS,
) -> None:
    """Enforce a sliding-window rate limit per user. Raises 429 if exceeded."""
    r = await get_redis(request)
    if r is None:
        return

    key = f"nexus:ratelimit:{user_id}"
    now = time.time()
    window_start = now - window

    pipe = r.pipeline()
    pipe.zremrangebyscore(key, 0, window_start)
    pipe.zadd(key, {str(now): now})
    pipe.zcard(key)
    pipe.expire(key, window)
    results = await pipe.execute()

    count = results[2]
    if count > limit:
        retry_after = int(window - (now - window_start))
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded. {limit} requests per {window}s allowed. Retry after {retry_after}s.",
            headers={"Retry-After": str(retry_after)},
        )


async def track_token_usage(
    request: Request,
    user_id: str,
    tokens: int,
) -> None:
    """Record token usage for budget tracking."""
    r = await get_redis(request)
    if r is None:
        return

    today = time.strftime("%Y-%m-%d")
    key = f"nexus:tokens:{user_id}:{today}"

    pipe = r.pipeline()
    pipe.incrby(key, tokens)
    pipe.expire(key, 86400 * 2)
    await pipe.execute()


async def check_token_budget(
    request: Request,
    user_id: str,
    user_role: str,
    daily_budget: int = DEFAULT_DAILY_TOKEN_BUDGET,
) -> None:
    """Check if user has exceeded their daily token budget. Admins are exempt."""
    if user_role == "admin":
        return

    r = await get_redis(request)
    if r is None:
        return

    today = time.strftime("%Y-%m-%d")
    key = f"nexus:tokens:{user_id}:{today}"
    used = await r.get(key)
    used_int = int(used) if used else 0

    if used_int >= daily_budget:
        raise HTTPException(
            status_code=429,
            detail=f"Daily token budget exceeded ({used_int:,}/{daily_budget:,} tokens). Resets at midnight UTC.",
        )


async def get_usage_stats(
    request: Request,
    user_id: str,
) -> dict[str, Any]:
    """Get rate limit and token usage stats for a user."""
    r = await get_redis(request)
    if r is None:
        return {"rate_limiting": "disabled", "reason": "Redis not available"}

    now = time.time()
    window_start = now - DEFAULT_WINDOW_SECONDS
    rate_key = f"nexus:ratelimit:{user_id}"
    await r.zremrangebyscore(rate_key, 0, window_start)
    request_count = await r.zcard(rate_key)

    today = time.strftime("%Y-%m-%d")
    token_key = f"nexus:tokens:{user_id}:{today}"
    tokens_used = int(await r.get(token_key) or 0)

    return {
        "requests_used": request_count,
        "requests_limit": DEFAULT_RATE_LIMIT,
        "requests_window_seconds": DEFAULT_WINDOW_SECONDS,
        "tokens_used_today": tokens_used,
        "daily_token_budget": DEFAULT_DAILY_TOKEN_BUDGET,
    }


async def close_redis() -> None:
    """Close the Redis connection on shutdown."""
    global _redis
    if _redis is not None:
        await _redis.aclose()
        _redis = None
