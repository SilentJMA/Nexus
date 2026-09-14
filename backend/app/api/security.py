"""Web-tier security headers.

Small, dedicated middleware that stamps the ~5 headers every backend response
should carry: MIME sniff protection, clickjacking protection, referrer scope,
Content-Security-Policy, opt-in HSTS (only when the request came in over
HTTPS — the reverse proxy sets ``X-Forwarded-Proto`` in that case), and a
Permissions-Policy that shuts off browser APIs Nexus doesn't use.

The CSP is strict-ish: strict on scripts and default sources, permissive on
inline styles (Next.js needs those today), and blocks framing entirely. A
future nonce-based CSP is intentionally deferred (a full frontend refactor —
see the wayfinder map's fog).

Frontend response headers live in ``frontend/next.config.js``'s ``headers()``
block; this module only covers the FastAPI-served surface.
"""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp

# ---------------------------------------------------------------------------
# Header values
# ---------------------------------------------------------------------------

CSP_POLICY = (
    "default-src 'self'; "
    "img-src 'self' data: https:; "
    "connect-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; "
    "font-src 'self' data:; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)

PERMISSIONS_POLICY = (
    "geolocation=(), camera=(), microphone=(), payment=(), usb=(), "
    "accelerometer=(), gyroscope=(), magnetometer=()"
)

HSTS_VALUE = "max-age=31536000; includeSubDomains"


STATIC_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Content-Security-Policy": CSP_POLICY,
    "Permissions-Policy": PERMISSIONS_POLICY,
}


def _is_https(request: Request) -> bool:
    """True when the request reached us over TLS (directly or via a proxy)."""
    if request.url.scheme == "https":
        return True
    forwarded = request.headers.get("x-forwarded-proto", "")
    return forwarded.lower().split(",")[0].strip() == "https"


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach a fixed set of security headers to every response.

    Existing values on the response are respected — a handler that sets its
    own CSP for a specific route (e.g. an embedded viewer) is not overridden.
    HSTS is only emitted when the request came in over HTTPS so that a
    ``./dev.sh`` browser session over plain HTTP doesn't get pinned to
    ``https://localhost``.
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        for header, value in STATIC_HEADERS.items():
            response.headers.setdefault(header, value)
        if _is_https(request):
            response.headers.setdefault("Strict-Transport-Security", HSTS_VALUE)
        return response


def install(app: ASGIApp) -> None:
    """Register the middleware on a FastAPI/Starlette app.

    Kept as a tiny helper so the wiring in ``main.py`` stays a one-liner and
    tests can exercise the middleware without duplicating the registration.
    """
    from starlette.applications import Starlette

    if isinstance(app, Starlette):
        app.add_middleware(SecurityHeadersMiddleware)
