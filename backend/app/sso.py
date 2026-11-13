"""Browser sign-in with OpenID Connect (authorisation-code flow with PKCE).

Interface (``app.state.sso``):

- ``enabled(settings)`` — is single sign-on configured?
- ``await begin(db, settings, redirect_uri) -> url`` — the address to send the
  browser to. Remembers state, nonce and PKCE verifier for ten minutes.
- ``await complete(db, settings, code=..., state=..., redirect_uri=..., ip, user_agent)
  -> (session_token, user)`` — everything between the provider's redirect and
  a session: state check, code exchange, ID-token validation, the gates
  (verified e-mail, allowed domains, required group), provisioning and role
  mapping. Raises ``LoginError`` with a reason code and a plain message.
- ``await end_session_url(settings)`` — where the provider wants the browser
  sent on logout, if it says.

Nothing here stores the ID token or asks for ``offline_access``. The HTTP
transport and the clock are injectable (tests use a fake identity provider).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx
from jose import JWTError, jwt
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import User, UserRole
from app.repositories.sessions import SessionsRepository, utcnow

logger = logging.getLogger(__name__)

SESSION_COOKIE = "nexus_session"
_DISCOVERY_TTL = 3600
_ROLE_RANK = {"viewer": 0, "member": 1, "admin": 2}
_ALGORITHMS = ["RS256", "ES256", "RS384", "RS512", "ES384", "PS256"]


class LoginError(Exception):
    """Sign-in was refused. ``reason`` is a stable code; ``message`` is for the user."""

    def __init__(self, reason: str, message: str, *, email: str | None = None) -> None:
        self.reason = reason
        self.message = message
        self.email = email
        super().__init__(message)


def email_fingerprint(email: str | None) -> str | None:
    """A stand-in for an address in audit entries about failed sign-ins."""
    if not email:
        return None
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()[:16]


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def mapped_role(claims: dict[str, Any], auth: Any) -> str:
    """The highest role the user's groups map to, else ``auth.default_role``."""
    groups = claims.get(auth.groups_claim or "groups") or []
    if isinstance(groups, str):
        groups = [groups]
    matched = [auth.role_mapping[g] for g in groups if g in (auth.role_mapping or {})]
    matched = [r for r in matched if r in _ROLE_RANK]
    if matched:
        return max(matched, key=_ROLE_RANK.__getitem__)
    return auth.default_role if auth.default_role in _ROLE_RANK else "member"


class SsoService:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None, clock: Any = utcnow) -> None:
        self.transport = transport
        self.clock = clock
        self._discovery: dict[str, tuple[float, dict[str, Any]]] = {}
        self._jwks: dict[str, tuple[float, dict[str, Any]]] = {}

    # --- configuration --------------------------------------------------------

    @staticmethod
    def enabled(settings: Any) -> bool:
        auth = settings.auth
        return bool(auth.oidc_issuer and auth.oidc_client_id)

    @staticmethod
    def provider_label(settings: Any) -> str:
        auth = settings.auth
        return auth.oidc_provider_label or (auth.oidc_provider or "single sign-on").replace("_", " ").title()

    def sessions(self, db: AsyncSession) -> SessionsRepository:
        return SessionsRepository(db, now=self.clock)

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=10.0, transport=self.transport)

    async def _discover(self, issuer: str) -> dict[str, Any]:
        cached = self._discovery.get(issuer)
        if cached and time.monotonic() - cached[0] < _DISCOVERY_TTL:
            return cached[1]
        async with self._client() as client:
            resp = await client.get(f"{issuer.rstrip('/')}/.well-known/openid-configuration")
            resp.raise_for_status()
            doc = resp.json()
        self._discovery[issuer] = (time.monotonic(), doc)
        return doc

    async def _keys(self, settings: Any, *, refresh: bool = False) -> dict[str, Any]:
        issuer = settings.auth.oidc_issuer
        cached = self._jwks.get(issuer)
        if cached and not refresh and time.monotonic() - cached[0] < _DISCOVERY_TTL:
            return cached[1]
        url = settings.auth.oidc_jwks_url or (await self._discover(issuer))["jwks_uri"]
        async with self._client() as client:
            resp = await client.get(url)
            resp.raise_for_status()
            keys = resp.json()
        self._jwks[issuer] = (time.monotonic(), keys)
        return keys

    # --- the flow ---------------------------------------------------------------

    async def begin(self, db: AsyncSession, settings: Any, redirect_uri: str) -> str:
        auth = settings.auth
        doc = await self._discover(auth.oidc_issuer)
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        await self.sessions(db).remember_login(state, nonce=nonce, code_verifier=verifier)
        params = {
            "response_type": "code",
            "client_id": auth.oidc_client_id,
            "redirect_uri": redirect_uri,
            "scope": "openid email profile",
            "state": state,
            "nonce": nonce,
            "code_challenge": _b64url(hashlib.sha256(verifier.encode()).digest()),
            "code_challenge_method": "S256",
        }
        sep = "&" if "?" in doc["authorization_endpoint"] else "?"
        return f"{doc['authorization_endpoint']}{sep}{urlencode(params)}"

    async def _exchange(self, settings: Any, code: str, verifier: str, redirect_uri: str) -> dict[str, Any]:
        auth = settings.auth
        doc = await self._discover(auth.oidc_issuer)
        data = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": auth.oidc_client_id,
            "code_verifier": verifier,
        }
        if auth.oidc_client_secret:
            data["client_secret"] = auth.oidc_client_secret
        async with self._client() as client:
            resp = await client.post(doc["token_endpoint"], data=data)
        if resp.status_code != 200:
            raise LoginError("code_exchange_failed", "The sign-in could not be completed. Try again.")
        return resp.json()

    async def _claims(self, settings: Any, id_token: str, nonce: str) -> dict[str, Any]:
        auth = settings.auth
        options = {"verify_at_hash": False}

        def decode(keys: dict[str, Any]) -> dict[str, Any]:
            return jwt.decode(
                id_token, keys, algorithms=_ALGORITHMS,
                audience=auth.oidc_audience or auth.oidc_client_id,
                issuer=auth.oidc_issuer, options=options,
            )

        try:
            try:
                claims = decode(await self._keys(settings))
            except JWTError:
                # The provider may have rotated its signing key since we cached.
                claims = decode(await self._keys(settings, refresh=True))
        except JWTError as exc:
            raise LoginError("invalid_token", "The sign-in response could not be verified.") from exc
        if not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
            raise LoginError("nonce_mismatch", "The sign-in response could not be verified.")
        return claims

    async def complete(
        self,
        db: AsyncSession,
        settings: Any,
        *,
        code: str,
        state: str,
        redirect_uri: str,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> tuple[str, User]:
        sessions = self.sessions(db)
        pending = await sessions.take_login(state) if state else None
        if pending is None:
            raise LoginError("invalid_state", "This sign-in link has expired or was already used. Start again.")
        if not code:
            raise LoginError("no_code", "The identity provider did not complete the sign-in.")

        tokens = await self._exchange(settings, code, pending.code_verifier, redirect_uri)
        id_token = tokens.get("id_token")
        if not id_token:
            raise LoginError("no_id_token", "The identity provider did not return an identity.")
        claims = await self._claims(settings, id_token, pending.nonce)

        auth = settings.auth
        sub, email = check_identity_claims(claims, auth)

        role = mapped_role(claims, auth)
        bootstrap = (auth.bootstrap_admin_email or "").strip().lower()
        name = (claims.get("name") or email).strip()

        user = await link_identity(db, sub, email, claims)
        if user is None:
            # The bootstrap admin is granted only on an address the provider
            # asserts as verified (the same rule as linking an account by e-mail).
            first_role = "admin" if bootstrap and email == bootstrap and claims.get("email_verified") is True else role
            user = User(email=email, name=name, role=UserRole(first_role), oidc_sub=sub)
            db.add(user)
        elif auth.sync_role_on_login:
            user.name = name
            # The bootstrap admin and locally promoted admins are not demoted
            # by a mapping that happens not to mention them.
            keep_admin = user.role == UserRole.admin and (email == bootstrap or not auth.role_mapping)
            if not keep_admin:
                user.role = UserRole(role)
        await db.flush()

        token = await sessions.create(
            user.id, max_hours=auth.session_max_hours, ip=ip, user_agent=user_agent,
        )
        return token, user

    async def end_session_url(self, settings: Any) -> str | None:
        try:
            return (await self._discover(settings.auth.oidc_issuer)).get("end_session_endpoint")
        except Exception:
            return None


def check_identity_claims(claims: dict[str, Any], auth: Any) -> tuple[str, str]:
    """The gates every OIDC identity must pass, browser sign-in or bearer token.

    Returns (sub, lower-cased email) or raises LoginError.
    """
    sub = claims.get("sub")
    email = (claims.get("email") or "").strip().lower()
    if not sub or not email:
        raise LoginError("missing_claims", "Your account has no e-mail address the app can use.")
    if claims.get("email_verified") is False:
        raise LoginError("email_not_verified", "Your e-mail address is not verified with the identity provider.",
                         email=email)
    domains = [d.strip().lower().lstrip("@") for d in (auth.allowed_email_domains or []) if d.strip()]
    if domains and email.rsplit("@", 1)[-1] not in domains:
        raise LoginError("domain_not_allowed", "Your e-mail domain may not sign in here.", email=email)
    groups = claims.get(auth.groups_claim or "groups") or []
    if isinstance(groups, str):
        groups = [groups]
    if auth.require_group and auth.require_group not in groups:
        raise LoginError("group_required", "Your account is not in the group that may use this app.", email=email)
    return str(sub), email


async def link_identity(db: AsyncSession, sub: str, email: str, claims: dict[str, Any]) -> User | None:
    """Find the user for this OIDC subject, linking an existing account by e-mail
    only when that is safe.

    An account is linked by e-mail only when the provider asserts the address is
    verified and the account is not already bound to a different subject;
    otherwise the sign-in is refused rather than handing over the account.
    """
    user = (await db.execute(select(User).where(User.oidc_sub == sub))).scalar_one_or_none()
    if user is not None:
        return user
    user = (await db.execute(select(User).where(func.lower(User.email) == email))).scalar_one_or_none()
    if user is None:
        return None
    if user.oidc_sub and user.oidc_sub != sub:
        raise LoginError("account_bound", "This e-mail address belongs to an account linked to another identity.",
                         email=email)
    if claims.get("email_verified") is not True:
        raise LoginError("email_not_verified", "Your e-mail address must be verified to link an existing account.",
                         email=email)
    user.oidc_sub = sub
    return user
