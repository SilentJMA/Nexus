"""Rate limiting and token-budget enforcement.

Redis-backed sliding-window request cap + daily token budget, tiered by
`user.role` from `config.rate_limits`. Per-user overrides on the users table
(`rate_limit_override` / `token_budget_override`) replace the tier when set.
Admins are exempt from both by default (`is_admin=True` short-circuits the
check).

Also exposes:
- `check_rate_limit_anon(request, ip)` — a much tighter per-IP bucket for
  unauthenticated endpoints (setup/status, invitation lookup + accept) that
  survives brute-force probes.
- `attach_rate_limit_headers(response, ...)` — writes the three standard
  `X-RateLimit-*` headers plus a `Retry-After` when appropriate. The check
  functions call this on their local `response` when the caller passes one.

The check functions raise ``HTTPException(429, ...)`` on breach; the caller
supplies a ``fastapi.Response`` (typed) if they want the throttle headers
attached on the 200 path too.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from fastapi import HTTPException, Request, Response
from redis.asyncio import Redis

logger = logging.getLogger(__name__)

WINDOW_SECONDS = 3600
_ANON_WINDOW_SECONDS = 60

_redis: Redis | None = None
# When Redis is down, re-probe at most this often instead of paying a failed
# connection attempt on every request.
_REDIS_RETRY_SECONDS = 30.0
_redis_retry_at = 0.0


async def get_redis(request: Request) -> Redis | None:
    """Get or create the Redis connection from app state."""
    global _redis, _redis_retry_at
    if _redis is not None:
        return _redis
    now = time.monotonic()
    if now < _redis_retry_at:
        return None

    settings = request.app.state.settings
    redis_url = getattr(settings, "redis_url", None) or "redis://localhost:6379/0"
    try:
        client = Redis.from_url(redis_url, decode_responses=True)
        await client.ping()
        _redis = client
        return _redis
    except Exception:
        logger.warning(
            "Redis is not reachable — rate limits and token budgets are NOT enforced "
            "(retrying in %ds)", int(_REDIS_RETRY_SECONDS),
        )
        _redis = None
        _redis_retry_at = now + _REDIS_RETRY_SECONDS
        return None


# ---------------------------------------------------------------------------
# Config resolution
# ---------------------------------------------------------------------------

def _tier_for(request: Request, role: str) -> tuple[int, int]:
    """Return (requests_per_hour, daily_token_budget) for a user's role."""
    cfg = getattr(request.app.state.settings, "rate_limits", None)
    if cfg is None or not cfg.enabled:
        return (100, 1_000_000)  # sane fallback if the config isn't wired
    tier = getattr(cfg, role, None) or cfg.member
    return (tier.requests_per_hour, tier.daily_token_budget)


def _resolve_user_limits(request: Request, user: Any) -> tuple[int, int]:
    """Merge role tier with per-user overrides. Admin caps are effectively unlimited."""
    role = getattr(user.role, "value", user.role) if user is not None else "viewer"
    req_per_hr, budget = _tier_for(request, role)
    override_req = getattr(user, "rate_limit_override", None)
    override_budget = getattr(user, "token_budget_override", None)
    if override_req is not None:
        req_per_hr = int(override_req)
    if override_budget is not None:
        budget = int(override_budget)
    return req_per_hr, budget


# ---------------------------------------------------------------------------
# Header helper
# ---------------------------------------------------------------------------

def attach_rate_limit_headers(
    response: Response | None,
    *,
    limit: int,
    remaining: int,
    reset_epoch: int,
    tokens_used: int | None = None,
    token_budget: int | None = None,
) -> None:
    """Stamp the standard X-RateLimit-* headers on a response.

    Called on the 200 path so the frontend can show "you have N requests
    left this hour" without waiting for a 429.
    """
    if response is None:
        return
    response.headers["X-RateLimit-Limit"] = str(limit)
    response.headers["X-RateLimit-Remaining"] = str(max(0, remaining))
    response.headers["X-RateLimit-Reset"] = str(reset_epoch)
    if tokens_used is not None and token_budget is not None:
        response.headers["X-Nexus-Tokens-Used"] = str(tokens_used)
        response.headers["X-Nexus-Tokens-Budget"] = str(token_budget)


# ---------------------------------------------------------------------------
# Authenticated request rate limit
# ---------------------------------------------------------------------------

async def check_rate_limit(
    request: Request,
    user: Any,
    *,
    response: Response | None = None,
) -> None:
    """Enforce the per-user sliding-window rate limit.

    Reads role from ``user.role`` and honours per-user overrides. Admins
    with the default admin tier (10,000/hour) effectively pass through.
    Attaches ``X-RateLimit-*`` headers to ``response`` when supplied.
    """
    role = getattr(user.role, "value", user.role)
    limit, _ = _resolve_user_limits(request, user)
    if limit <= 0:
        return  # 0 = disabled

    r = await get_redis(request)
    if r is None:
        return

    key = f"nexus:ratelimit:{user.id}"
    now = time.time()
    window_start = now - WINDOW_SECONDS

    pipe = r.pipeline()
    pipe.zremrangebyscore(key, 0, window_start)
    pipe.zadd(key, {str(now): now})
    pipe.zcard(key)
    pipe.expire(key, WINDOW_SECONDS)
    results = await pipe.execute()

    count = int(results[2])
    reset_epoch = int(now + WINDOW_SECONDS)
    remaining = max(0, limit - count)
    attach_rate_limit_headers(
        response, limit=limit, remaining=remaining, reset_epoch=reset_epoch,
    )

    if count > limit:
        retry_after = int(WINDOW_SECONDS)
        raise HTTPException(
            status_code=429,
            detail=(
                f"Rate limit exceeded. {limit} requests per hour allowed "
                f"for role '{role}'. Retry after {retry_after}s."
            ),
            headers={
                "Retry-After": str(retry_after),
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
                "X-RateLimit-Reset": str(reset_epoch),
            },
        )


# ---------------------------------------------------------------------------
# Small per-action limits (exports, identity reveals, failed sign-ins)
# ---------------------------------------------------------------------------

# Used when Redis is unreachable, so these limits still hold on one worker.
_local_hits: dict[str, list[float]] = {}
_LOCAL_HITS_MAX_KEYS = 10_000


async def hit_action_limit(
    request: Request, key: str, *, limit: int, window_seconds: int, count: bool = True,
) -> bool:
    """Record one use of ``key`` and say whether it is now over ``limit``.

    A sliding window. Counted in Redis when it is reachable; otherwise in this
    process, which still stops a single client hammering a single worker.
    ``count=False`` only checks.
    """
    if limit <= 0:
        return False
    now = time.time()
    r = None
    try:
        r = await get_redis(request)
    except Exception:
        r = None
    if r is not None:
        try:
            full = f"nexus:action:{key}"
            pipe = r.pipeline()
            pipe.zremrangebyscore(full, 0, now - window_seconds)
            if count:
                pipe.zadd(full, {f"{now}:{id(request)}": now})
            pipe.zcard(full)
            pipe.expire(full, window_seconds)
            results = await pipe.execute()
            return int(results[2 if count else 1]) > limit - (0 if count else 1)
        except Exception:
            logger.warning("Action limit fell back to in-process counting", exc_info=True)
    hits = [t for t in _local_hits.get(key, ()) if t > now - window_seconds]
    if count:
        hits.append(now)
    if len(_local_hits) >= _LOCAL_HITS_MAX_KEYS and key not in _local_hits:
        _local_hits.clear()
    _local_hits[key] = hits
    return len(hits) > limit - (0 if count else 1)


async def enforce_action_limit(
    request: Request, key: str, *, limit: int, window_seconds: int, what: str,
) -> None:
    """Raise 429 once ``key`` has been used more than ``limit`` times in the window."""
    if await hit_action_limit(request, key, limit=limit, window_seconds=window_seconds):
        raise HTTPException(
            status_code=429,
            detail=f"Too many {what}. At most {limit} per {max(1, window_seconds // 60)} minutes.",
            headers={"Retry-After": str(window_seconds)},
        )


# ---------------------------------------------------------------------------
# Anonymous IP bucket
# ---------------------------------------------------------------------------

async def check_rate_limit_anon(request: Request) -> None:
    """Per-IP bucket for unauthenticated endpoints.

    Applied to `/setup/status`, `/setup/create-admin`, `/invitations/lookup`,
    `/invitations/accept` — anything a fresh attacker can hit without an
    account. Configurable via ``rate_limits.anon_requests_per_minute``.
    """
    cfg = getattr(request.app.state.settings, "rate_limits", None)
    if cfg is None or not cfg.enabled:
        return
    limit = cfg.anon_requests_per_minute
    if limit <= 0:
        return

    r = await get_redis(request)
    if r is None:
        return

    ip = _client_ip(request)
    key = f"nexus:ratelimit:anon:{ip}"
    now = time.time()
    window_start = now - _ANON_WINDOW_SECONDS

    pipe = r.pipeline()
    pipe.zremrangebyscore(key, 0, window_start)
    pipe.zadd(key, {str(now): now})
    pipe.zcard(key)
    pipe.expire(key, _ANON_WINDOW_SECONDS)
    results = await pipe.execute()

    count = int(results[2])
    if count > limit:
        raise HTTPException(
            status_code=429,
            detail=f"Too many requests from this IP ({limit}/min max).",
            headers={"Retry-After": str(_ANON_WINDOW_SECONDS)},
        )


def _client_ip(request: Request) -> str:
    """Best-effort client IP for anonymous limiting.

    Prefers ``X-Forwarded-For`` (Caddy/nginx populates this in prod) then
    falls back to ``request.client.host``. Trusts the first hop only — the
    reverse proxy is trusted, anything upstream is data.
    """
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()
    client = request.client
    return client.host if client else "unknown"


# ---------------------------------------------------------------------------
# Token budget
# ---------------------------------------------------------------------------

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
    user: Any,
    *,
    response: Response | None = None,
    reserve: int = 0,
) -> int:
    """Enforce the per-user daily token budget.

    With ``reserve`` > 0 the estimate is added to the counter atomically
    before the work starts (and refused if it would not fit), so concurrent
    requests cannot all pass the check against the same headroom. Returns the
    number of tokens reserved; the caller settles the difference with
    ``track_token_usage(actual - reserved)`` once the real usage is known.

    Admin's default tier (10M) makes the check effectively pass; explicit
    per-user override wins. Attaches ``X-Nexus-Tokens-*`` headers to
    ``response`` when supplied.
    """
    role = getattr(user.role, "value", user.role)
    if role == "admin" and getattr(user, "token_budget_override", None) is None:
        return 0

    _, budget = _resolve_user_limits(request, user)
    if budget <= 0:
        return 0

    r = await get_redis(request)
    if r is None:
        return 0

    today = time.strftime("%Y-%m-%d")
    key = f"nexus:tokens:{user.id}:{today}"
    if reserve > 0:
        pipe = r.pipeline()
        pipe.incrby(key, reserve)
        pipe.expire(key, 86400 * 2)
        after, _ = await pipe.execute()
        used_int = int(after) - reserve
        if used_int >= budget:
            await r.decrby(key, reserve)
    else:
        used = await r.get(key)
        used_int = int(used) if used else 0

    attach_rate_limit_headers(
        response, limit=0, remaining=0, reset_epoch=0,
        tokens_used=used_int, token_budget=budget,
    )
    # Clear the request-rate placeholders that attach_rate_limit_headers
    # emits — token budget doesn't own those; the caller's request-rate
    # check does.
    if response is not None:
        for h in ("X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset"):
            if response.headers.get(h) == "0":
                response.headers.pop(h, None)

    if used_int >= budget:
        raise HTTPException(
            status_code=429,
            detail=(
                f"Daily token budget exceeded ({used_int:,}/{budget:,} tokens "
                f"for role '{role}'). Resets at midnight UTC."
            ),
            headers={
                "X-Nexus-Tokens-Used": str(used_int),
                "X-Nexus-Tokens-Budget": str(budget),
            },
        )
    return reserve


# ---------------------------------------------------------------------------
# Usage stats (for /api/usage)
# ---------------------------------------------------------------------------

async def get_usage_stats(
    request: Request,
    user: Any,
) -> dict[str, Any]:
    """Return current rate-limit + token-budget usage for a user."""
    limit, budget = _resolve_user_limits(request, user)
    role = getattr(user.role, "value", user.role)

    r = await get_redis(request)
    if r is None:
        return {
            "role": role,
            "requests_used": 0,
            "requests_limit": limit,
            "requests_window_seconds": WINDOW_SECONDS,
            "tokens_used_today": 0,
            "daily_token_budget": budget,
        }

    now = time.time()
    window_start = now - WINDOW_SECONDS
    rate_key = f"nexus:ratelimit:{user.id}"
    requests_used = int(await r.zcount(rate_key, window_start, now))

    today = time.strftime("%Y-%m-%d")
    tokens_key = f"nexus:tokens:{user.id}:{today}"
    tokens_used = int(await r.get(tokens_key) or 0)

    return {
        "role": role,
        "requests_used": requests_used,
        "requests_limit": limit,
        "requests_window_seconds": WINDOW_SECONDS,
        "tokens_used_today": tokens_used,
        "daily_token_budget": budget,
    }


async def forget_user(request: Request, user_id: Any) -> None:
    """Drop a user's rate-limit and token-budget counters. Best effort."""
    try:
        r = await get_redis(request)
        if r is None:
            return
        await r.delete(f"nexus:ratelimit:{user_id}")
        async for key in r.scan_iter(match=f"nexus:tokens:{user_id}:*"):
            await r.delete(key)
    except Exception:
        logger.warning("Could not clear rate-limit counters for an erased user", exc_info=True)


async def close_redis() -> None:
    global _redis
    if _redis is not None:
        try:
            await _redis.close()
        except Exception:
            pass
        _redis = None
