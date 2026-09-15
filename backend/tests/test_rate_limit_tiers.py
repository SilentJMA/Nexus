"""Unit tests for the rate-limit tier resolution + header helpers.

Redis-backed paths are exercised in integration tests elsewhere; these
tests pin the pure-Python logic (tier lookup, per-user override precedence,
header emission).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import Response

from app.api.ratelimit import (
    _resolve_user_limits,
    _tier_for,
    attach_rate_limit_headers,
)
from app.config import RateLimitTier, RateLimitsConfig


def _fake_request(cfg: RateLimitsConfig | None = None) -> SimpleNamespace:
    """Build the smallest fake Request the resolver reads."""
    settings = SimpleNamespace(rate_limits=cfg or RateLimitsConfig())
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=settings)))


def _user(role: str = "member", *, rate_override: int | None = None, token_override: int | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        id="u-1",
        role=SimpleNamespace(value=role),
        rate_limit_override=rate_override,
        token_budget_override=token_override,
    )


# ---------------------------------------------------------- tier lookup --


def test_tier_for_member_default() -> None:
    req = _fake_request()
    assert _tier_for(req, "member") == (200, 1_000_000)


def test_tier_for_viewer_default() -> None:
    req = _fake_request()
    assert _tier_for(req, "viewer") == (60, 250_000)


def test_tier_for_admin_default_is_generous() -> None:
    req = _fake_request()
    limit, budget = _tier_for(req, "admin")
    assert limit >= 10_000 and budget >= 10_000_000


def test_tier_for_unknown_role_falls_back_to_member() -> None:
    req = _fake_request()
    assert _tier_for(req, "banana") == _tier_for(req, "member")


def test_disabled_config_returns_fallback_limits() -> None:
    req = _fake_request(RateLimitsConfig(enabled=False))
    limit, budget = _tier_for(req, "viewer")
    assert limit > 0 and budget > 0


def test_custom_tier_overrides_default() -> None:
    cfg = RateLimitsConfig(
        member=RateLimitTier(requests_per_hour=999, daily_token_budget=42_000),
    )
    req = _fake_request(cfg)
    assert _tier_for(req, "member") == (999, 42_000)


# ------------------------------------------------------------ overrides --


def test_no_override_returns_tier() -> None:
    req = _fake_request()
    assert _resolve_user_limits(req, _user("member")) == (200, 1_000_000)


def test_rate_override_replaces_tier_rate_only() -> None:
    req = _fake_request()
    limit, budget = _resolve_user_limits(req, _user("member", rate_override=42))
    assert limit == 42
    assert budget == 1_000_000  # unchanged


def test_token_override_replaces_tier_budget_only() -> None:
    req = _fake_request()
    limit, budget = _resolve_user_limits(req, _user("viewer", token_override=500_000))
    assert limit == 60
    assert budget == 500_000


def test_both_overrides_replace_both() -> None:
    req = _fake_request()
    assert _resolve_user_limits(
        req, _user("member", rate_override=1, token_override=2),
    ) == (1, 2)


# ------------------------------------------------------------- headers --


def test_attach_rate_limit_headers_writes_all_three() -> None:
    resp = Response()
    attach_rate_limit_headers(resp, limit=200, remaining=42, reset_epoch=1700000000)
    assert resp.headers["X-RateLimit-Limit"] == "200"
    assert resp.headers["X-RateLimit-Remaining"] == "42"
    assert resp.headers["X-RateLimit-Reset"] == "1700000000"


def test_attach_rate_limit_headers_optional_token_pair() -> None:
    resp = Response()
    attach_rate_limit_headers(
        resp, limit=10, remaining=5, reset_epoch=0,
        tokens_used=100, token_budget=1000,
    )
    assert resp.headers["X-Nexus-Tokens-Used"] == "100"
    assert resp.headers["X-Nexus-Tokens-Budget"] == "1000"


def test_attach_rate_limit_headers_clamps_negative_remaining() -> None:
    resp = Response()
    attach_rate_limit_headers(resp, limit=10, remaining=-5, reset_epoch=0)
    assert resp.headers["X-RateLimit-Remaining"] == "0"


def test_attach_rate_limit_headers_none_response_is_noop() -> None:
    attach_rate_limit_headers(None, limit=1, remaining=1, reset_epoch=0)  # doesn't raise
