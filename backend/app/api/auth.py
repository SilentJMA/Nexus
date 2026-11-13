"""Authentication and authorization middleware."""

from __future__ import annotations

import hashlib
import logging
import time
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import Depends, HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader, HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import load_settings
from app.models.schema import ApiKey, User, UserRole

logger = logging.getLogger(__name__)

api_key_header = APIKeyHeader(name="DK-API-Key", auto_error=False)
bearer_scheme = HTTPBearer(auto_error=False)

_jwks_cache: dict | None = None
_jwks_cache_at: float = 0.0
_JWKS_TTL = 3600


def _hash_key(raw_key: str) -> str:
    """SHA-256 hash of a raw API key for constant-time comparison against stored hashes."""
    return hashlib.sha256(raw_key.encode()).hexdigest()


async def get_current_user(
    request: Request,
    api_key: str | None = Security(api_key_header),
    bearer: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
) -> User:
    """Resolve the authenticated user.

    Order: ``DK-API-Key`` header, ``Authorization: Bearer``, then the browser
    session cookie. A request that presents a key or token is judged on that
    alone. A cookie-authenticated request that changes something must come
    from our own pages (Origin / Referer check), since browsers attach
    cookies to requests other sites trigger.
    """
    token: str | None = api_key or (bearer.credentials if bearer else None)
    db: AsyncSession = request.state.db

    if not token:
        user = await _user_from_session(request, db)
        if user is not None:
            return user
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication credentials",
        )

    await _refuse_if_locked_out(request, token)

    # API key authentication
    key_hash = _hash_key(token)
    result = await db.execute(
        select(ApiKey).where(ApiKey.key_hash == key_hash)
    )
    api_key_row = result.scalar_one_or_none()
    if api_key_row is not None:
        auth_settings = request.app.state.settings.auth
        # API keys switched off: refuse them, unless single sign-on is not set
        # up, in which case keys are the only way in and refusing would lock
        # everyone out.
        if not auth_settings.allow_api_keys and auth_settings.oidc_issuer:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="API keys are disabled")
        now = datetime.now(timezone.utc)
        if api_key_row.expires_at is not None and now >= api_key_row.expires_at:
            await _note_expired_use(request, db, api_key_row)
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="API key expired")
        user_result = await db.execute(
            select(User).where(User.id == api_key_row.user_id)
        )
        user = user_result.scalar_one_or_none()
        if user is not None:
            # "Last used" moves at most once a minute, so reads stay cheap.
            last = api_key_row.last_used_at
            if last is None or now - last >= _LAST_USED_INTERVAL:
                await db.execute(update(ApiKey).where(ApiKey.id == api_key_row.id).values(last_used_at=now))
                await db.commit()
            # A project-scoped key reads only its project (see access.read_scope).
            user.key_project_id = api_key_row.project_id
            return user

    # OIDC JWT validation
    user = await _validate_oidc_token(db, token)
    if user is not None:
        return user

    await _count_failed_auth(request, token)
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid authentication credentials",
    )


_LAST_USED_INTERVAL = timedelta(minutes=1)


def _client_address(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _failed_auth_keys(request: Request, token: str) -> list[str]:
    # The first characters of a key identify it without being the key.
    return [f"authfail:ip:{_client_address(request)}", f"authfail:key:{token[:8]}"]


async def _refuse_if_locked_out(request: Request, token: str) -> None:
    """Too many failed attempts from this address, or for this key prefix: wait."""
    from app.api.ratelimit import hit_action_limit

    auth = request.app.state.settings.auth
    window = max(1, int(auth.failed_auth_window_minutes)) * 60
    for key in _failed_auth_keys(request, token):
        if await hit_action_limit(request, key, limit=auth.failed_auth_limit, window_seconds=window, count=False):
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed sign-in attempts. Try again later.",
                headers={"Retry-After": str(window)},
            )


async def _count_failed_auth(request: Request, token: str) -> None:
    from app.api.ratelimit import hit_action_limit

    auth = request.app.state.settings.auth
    window = max(1, int(auth.failed_auth_window_minutes)) * 60
    for key in _failed_auth_keys(request, token):
        await hit_action_limit(request, key, limit=auth.failed_auth_limit, window_seconds=window)


async def _note_expired_use(request: Request, db: AsyncSession, key: ApiKey) -> None:
    """Audit the use of an expired key: at most one entry per key per hour."""
    from app.api.ratelimit import hit_action_limit
    from app.repositories.audit import AuditRepository

    if await hit_action_limit(request, f"expired:{key.id}", limit=1, window_seconds=3600):
        return
    await AuditRepository(db).record(
        key.user_id, "api_key_expired_use", f"api_keys/{key.id}", {"name": key.name},
        _client_address(request),
    )
    await db.commit()


_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


async def _user_from_session(request: Request, db: AsyncSession) -> User | None:
    """The user behind the session cookie, if it is present and still valid."""
    from app.sso import SESSION_COOKIE

    cookie = request.cookies.get(SESSION_COOKIE)
    sso = getattr(request.app.state, "sso", None)
    if not cookie or sso is None:
        return None
    resolved = await sso.sessions(db).resolve(
        cookie, idle_minutes=request.app.state.settings.auth.session_idle_minutes,
    )
    # Either the sliding stamp moved or a timed-out session was removed.
    await db.commit()
    if resolved is None:
        return None
    if request.method in _UNSAFE_METHODS:
        from app.api.auth_routes import same_origin

        if not same_origin(request):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This request did not come from the application.",
            )
    return resolved.user


async def _fetch_jwks(issuer: str, jwks_url: str) -> dict:
    """Fetch the JWKS from the OIDC provider, cached for 1 hour."""
    global _jwks_cache, _jwks_cache_at

    if _jwks_cache and (time.time() - _jwks_cache_at) < _JWKS_TTL:
        return _jwks_cache

    async with httpx.AsyncClient(timeout=10.0) as client:
        if not jwks_url:
            config_url = f"{issuer.rstrip('/')}/.well-known/openid-configuration"
            resp = await client.get(config_url)
            resp.raise_for_status()
            jwks_url = resp.json()["jwks_uri"]

        resp = await client.get(jwks_url)
        resp.raise_for_status()
        _jwks_cache = resp.json()
        _jwks_cache_at = time.time()
        return _jwks_cache


async def _validate_oidc_token(db: AsyncSession, token: str) -> User | None:
    """Validate an OIDC JWT token and return the associated user.

    Verifies the token signature against the issuer's JWKS, checks expiry and
    audience claims, then looks up or auto-provisions the user.
    """
    settings = load_settings()
    if not settings.auth.oidc_issuer:
        return None

    try:
        jwks = await _fetch_jwks(
            settings.auth.oidc_issuer,
            settings.auth.oidc_jwks_url,
        )
        payload = jwt.decode(
            token,
            jwks,
            algorithms=["RS256", "ES256"],
            audience=settings.auth.oidc_audience or settings.auth.oidc_client_id,
            issuer=settings.auth.oidc_issuer,
        )
    except JWTError:
        return None
    except httpx.HTTPError:
        logger.warning("Failed to fetch OIDC JWKS from %s", settings.auth.oidc_issuer)
        return None

    from app.sso import LoginError, check_identity_claims, link_identity

    # The same gates as browser sign-in: verified e-mail, allowed domain,
    # required group, and safe account linking.
    try:
        sub, email = check_identity_claims(payload, settings.auth)
        user = await link_identity(db, sub, email, payload)
    except LoginError as exc:
        logger.info("OIDC bearer token refused: %s", exc.reason)
        return None
    if user is None:
        user = User(
            email=email,
            name=(payload.get("name") or email),
            role=UserRole(settings.auth.default_role),
            oidc_sub=sub,
        )
        db.add(user)
        logger.info("Auto-provisioned OIDC user: %s (%s)", email, sub)
    await db.flush()
    await db.commit()
    return user


def require_role(*roles: str):
    """Dependency that enforces the user has one of the specified roles."""

    async def _check(user: User = Depends(get_current_user)) -> User:
        if user.role.value not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role.value}' is not authorized for this action",
            )
        return user

    return _check


async def require_account_access(user: User = Depends(get_current_user)) -> User:
    """For routes that act on the whole account (keys, export, memory, history).

    A project-scoped API key reads only its project, so it may not reach
    account-wide data or actions; the owner uses a browser session or an
    unscoped key for those.
    """
    if getattr(user, "key_project_id", None) is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This API key is limited to one project and cannot be used for account-wide actions.",
        )
    return user
