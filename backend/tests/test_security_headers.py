"""Unit tests for the SecurityHeadersMiddleware."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.security import (
    CSP_POLICY,
    HSTS_VALUE,
    PERMISSIONS_POLICY,
    SecurityHeadersMiddleware,
)


def _build_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/ping")
    async def ping() -> dict[str, str]:
        return {"ok": "yes"}

    return app


@pytest.mark.asyncio
async def test_static_headers_present_on_plain_http() -> None:
    async with AsyncClient(transport=ASGITransport(app=_build_app()), base_url="http://test") as client:
        resp = await client.get("/ping")

    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert resp.headers["content-security-policy"] == CSP_POLICY
    assert resp.headers["permissions-policy"] == PERMISSIONS_POLICY
    # HSTS must NOT fire over plaintext.
    assert "strict-transport-security" not in resp.headers


@pytest.mark.asyncio
async def test_hsts_fires_when_x_forwarded_proto_is_https() -> None:
    async with AsyncClient(transport=ASGITransport(app=_build_app()), base_url="http://test") as client:
        resp = await client.get("/ping", headers={"X-Forwarded-Proto": "https"})
    assert resp.headers["strict-transport-security"] == HSTS_VALUE


@pytest.mark.asyncio
async def test_hsts_handles_forwarded_proto_list() -> None:
    """X-Forwarded-Proto may be a comma-separated chain — we only care about the first."""
    async with AsyncClient(transport=ASGITransport(app=_build_app()), base_url="http://test") as client:
        resp = await client.get("/ping", headers={"X-Forwarded-Proto": "https, http"})
    assert resp.headers["strict-transport-security"] == HSTS_VALUE


@pytest.mark.asyncio
async def test_route_can_override_header() -> None:
    """A handler that sets its own CSP for a specific route wins — the middleware uses setdefault."""
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/embed")
    async def embed():
        from starlette.responses import JSONResponse
        return JSONResponse(
            {"ok": True},
            headers={"Content-Security-Policy": "default-src *"},
        )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/embed")

    assert resp.headers["content-security-policy"] == "default-src *"
    # Other headers still applied.
    assert resp.headers["x-frame-options"] == "DENY"


@pytest.mark.asyncio
async def test_csp_contains_expected_directives() -> None:
    """Sanity check: the strict-ish policy names the directives we rely on."""
    for directive in ("default-src", "script-src", "frame-ancestors 'none'", "form-action 'self'"):
        assert directive in CSP_POLICY
