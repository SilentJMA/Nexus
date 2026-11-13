"""Sign-in, sign-out and session administration (thin adapters over app.sso)."""

from __future__ import annotations

import hmac
import html
import logging
from typing import Any
from urllib.parse import parse_qs, urlparse, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user, require_role
from app.api.ratelimit import check_rate_limit_anon
from app.models.schema import User
from app.repositories.audit import AuditRepository
from app.sso import SESSION_COOKIE, LoginError, SsoService, email_fingerprint

logger = logging.getLogger(__name__)

auth_router = APIRouter(prefix="/api")


def _public_origin(request: Request) -> str:
    """The address the browser used: configured URL, else what the proxy reports."""
    configured = (request.app.state.settings.app.url or "").rstrip("/")
    if configured:
        return configured
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc)
    return f"{proto}://{host.split(',')[0].strip()}"


def _redirect_uri(request: Request) -> str:
    return f"{_public_origin(request)}/api/auth/callback"


def _is_https(request: Request) -> bool:
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    return proto == "https" or _public_origin(request).startswith("https://")


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def _sso(request: Request) -> SsoService:
    return request.app.state.sso


@auth_router.get("/auth/config")
async def auth_config(request: Request) -> dict[str, Any]:
    """Public: how this installation signs people in."""
    settings = request.app.state.settings
    enabled = SsoService.enabled(settings)
    return {
        "sso_enabled": enabled,
        "provider_label": SsoService.provider_label(settings) if enabled else None,
        "login_url": "/api/auth/login" if enabled else None,
        "api_keys_enabled": bool(settings.auth.allow_api_keys),
        # A fresh single-sign-on install with no bootstrap admin still needs
        # the first admin to be created by hand.
        "bootstrap_admin_configured": bool(settings.auth.bootstrap_admin_email),
    }


LOGIN_STATE_COOKIE = "nexus_login_state"


@auth_router.get("/auth/login")
async def login(request: Request) -> Response:
    await check_rate_limit_anon(request)
    settings = request.app.state.settings
    if not SsoService.enabled(settings):
        raise HTTPException(status_code=404, detail="Single sign-on is not configured")
    db: AsyncSession = request.state.db
    try:
        url = await _sso(request).begin(db, settings, _redirect_uri(request))
    except Exception:
        logger.exception("Could not reach the identity provider")
        return _refused("The identity provider cannot be reached. Try again in a moment.", status=502)
    await db.commit()
    response = RedirectResponse(url, status_code=302)
    # Tie the sign-in to this browser: the callback must come back with the
    # same state in this cookie, so a callback link sent to someone else fails.
    state = parse_qs(urlparse(url).query).get("state", [""])[0]
    response.set_cookie(
        LOGIN_STATE_COOKIE, state, httponly=True, secure=_is_https(request), samesite="lax",
        path="/api/auth", max_age=600,
    )
    return response


def _refused(message: str, status: int = 403) -> HTMLResponse:
    body = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<title>Sign-in was not completed</title>"
        "<style>body{font-family:system-ui,sans-serif;max-width:32rem;margin:15vh auto;padding:0 1.5rem;"
        "color:#1b1f2a;line-height:1.5}a{color:#2348c7}</style></head><body>"
        "<h1 style='font-size:1.25rem'>Sign-in was not completed</h1>"
        f"<p>{html.escape(message)}</p><p><a href='/setup'>Back to sign-in</a></p></body></html>"
    )
    return HTMLResponse(body, status_code=status, headers={"Cache-Control": "no-store"})


@auth_router.get("/auth/callback")
async def callback(request: Request, code: str = "", state: str = "", error: str = "") -> Response:
    await check_rate_limit_anon(request)
    settings = request.app.state.settings
    if not SsoService.enabled(settings):
        raise HTTPException(status_code=404, detail="Single sign-on is not configured")
    db: AsyncSession = request.state.db
    audit = AuditRepository(db)
    ip = _client_ip(request)
    try:
        if error:
            raise LoginError("provider_error", "The identity provider did not sign you in.")
        bound = request.cookies.get(LOGIN_STATE_COOKIE, "")
        if not state or not bound or not hmac.compare_digest(bound, state):
            raise LoginError("state_not_bound", "This sign-in was started in another browser. Start again here.")
        token, user = await _sso(request).complete(
            db, settings, code=code, state=state, redirect_uri=_redirect_uri(request),
            ip=ip, user_agent=request.headers.get("user-agent"),
        )
    except LoginError as exc:
        await db.rollback()
        # Reason code and a fingerprint of the address: never the address itself.
        await audit.record(None, "login_failure", "auth", {
            "reason": exc.reason, **({"email_hash": email_fingerprint(exc.email)} if exc.email else {}),
        }, ip)
        await db.commit()
        return _refused(exc.message)
    except Exception:
        await db.rollback()
        logger.exception("Sign-in failed unexpectedly")
        await audit.record(None, "login_failure", "auth", {"reason": "internal_error"}, ip)
        await db.commit()
        return _refused("The sign-in could not be completed. Try again.", status=502)

    await audit.record(user.id, "login_success", "auth", {"method": "oidc"}, ip)
    await db.commit()

    # No token of any kind is left in the address bar: a plain redirect home.
    response = RedirectResponse("/", status_code=302)
    response.set_cookie(
        SESSION_COOKIE, token, httponly=True, secure=_is_https(request), samesite="lax", path="/",
        max_age=int(settings.auth.session_max_hours * 3600),
    )
    response.delete_cookie(LOGIN_STATE_COOKIE, path="/api/auth")
    response.headers["Cache-Control"] = "no-store"
    return response


@auth_router.post("/auth/logout")
async def logout(request: Request, user: User = Depends(get_current_user)) -> Response:
    """End the browser session. Returns the provider's sign-out address, if any."""
    from fastapi.responses import JSONResponse

    db: AsyncSession = request.state.db
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        await _sso(request).sessions(db).revoke(token)
    await AuditRepository(db).record(user.id, "logout", "auth", {}, _client_ip(request))
    await db.commit()
    settings = request.app.state.settings
    end_session = await _sso(request).end_session_url(settings) if SsoService.enabled(settings) else None
    response = JSONResponse({"ok": True, "end_session_url": end_session})
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@auth_router.get("/admin/sessions")
async def list_sessions(request: Request, admin: User = Depends(require_role("admin"))) -> list[dict[str, Any]]:
    return await _sso(request).sessions(request.state.db).list_active()


@auth_router.delete("/admin/sessions/{session_id}", status_code=204, response_model=None)
async def revoke_session(
    session_id: str, request: Request, admin: User = Depends(require_role("admin")),
) -> None:
    if len(session_id) < 12 or not all(c in "0123456789abcdef" for c in session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    db: AsyncSession = request.state.db
    owner = await _sso(request).sessions(db).revoke_by_prefix(session_id)
    if owner is None:
        raise HTTPException(status_code=404, detail="Session not found")
    await AuditRepository(db).record(admin.id, "session_revoked", f"sessions/{session_id[:16]}", {"by": "admin"})
    await db.commit()


def same_origin(request: Request) -> bool:
    """Did this request come from our own pages? (cookie-authenticated writes only)"""
    source = request.headers.get("origin") or request.headers.get("referer")
    if not source:
        return False
    host = (urlsplit(source).netloc or "").lower()
    if not host:
        return False
    settings = request.app.state.settings
    ours = {
        (request.headers.get("host") or "").lower(),
        (request.headers.get("x-forwarded-host") or "").split(",")[0].strip().lower(),
        urlsplit(settings.app.url or "").netloc.lower(),
        *(urlsplit(o).netloc.lower() for o in settings.server.cors_origins),
    }
    return host in {h for h in ours if h}
