"""Browser sign-in with OIDC and server-side sessions (C05).

The identity provider is in-process: an RSA key generated here, with discovery,
JWKS and the token endpoint served through ``httpx.MockTransport``.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import pytest_asyncio
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jose import jwk, jwt
from sqlalchemy import text

from app.sso import SESSION_COOKIE, SsoService, mapped_role

ISSUER = "https://idp.example.test"
CLIENT_ID = "nexus-web"
ORIGIN = "http://testserver"


def _keypair(kid: str):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
    ).decode()
    public = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode()
    return private, {**jwk.construct(public, "RS256").to_dict(), "kid": kid, "use": "sig", "alg": "RS256"}


class FakeIdp:
    """Just enough of an OpenID provider: discovery, keys, and a token endpoint."""

    def __init__(self) -> None:
        self.private, self.public_jwk = _keypair("k1")
        self.other_private, _ = _keypair("k1")      # same kid, different key: a forgery
        self.codes: dict[str, dict] = {}            # code -> claims overrides
        self.token_requests: list[dict] = []
        self.end_session = True

    def grant(self, code: str, **claims) -> None:
        self.codes[code] = claims

    def id_token(self, nonce: str, overrides: dict) -> str:
        now = int(time.time())
        claims = {
            "iss": ISSUER, "aud": CLIENT_ID, "sub": "sub-" + overrides.get("email", "x"),
            "iat": now, "exp": now + 300, "nonce": nonce,
            "email": "alice@example.test", "email_verified": True, "name": "Alice Example",
        }
        signing_key = self.other_private if overrides.pop("_forged", False) else self.private
        claims.update(overrides)
        return jwt.encode(claims, signing_key, algorithm="RS256", headers={"kid": "k1"})

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/.well-known/openid-configuration":
            doc = {
                "issuer": ISSUER,
                "authorization_endpoint": f"{ISSUER}/authorize",
                "token_endpoint": f"{ISSUER}/token",
                "jwks_uri": f"{ISSUER}/jwks",
            }
            if self.end_session:
                doc["end_session_endpoint"] = f"{ISSUER}/logout"
            return httpx.Response(200, json=doc)
        if path == "/jwks":
            return httpx.Response(200, json={"keys": [self.public_jwk]})
        if path == "/token":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            self.token_requests.append(form)
            overrides = self.codes.pop(form.get("code", ""), None)
            if overrides is None:
                return httpx.Response(400, json={"error": "invalid_grant"})
            nonce = overrides.pop("_nonce")
            return httpx.Response(200, json={
                "access_token": "at", "token_type": "Bearer", "id_token": self.id_token(nonce, dict(overrides)),
            })
        return httpx.Response(404)


class Clock:
    def __init__(self) -> None:
        self.now = datetime.now(timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs) -> None:
        self.now += timedelta(**kwargs)


@pytest_asyncio.fixture(loop_scope="session")
async def sso(client, engine):
    """Single sign-on configured against the fake provider, with a movable clock."""
    app = client._transport.app
    auth = app.state.settings.auth
    saved = auth.model_copy()
    saved_sso = app.state.sso
    idp, clock = FakeIdp(), Clock()
    auth.oidc_issuer, auth.oidc_client_id, auth.oidc_client_secret = ISSUER, CLIENT_ID, "s3cr3t-for-tests"
    auth.oidc_provider, auth.oidc_audience, auth.oidc_jwks_url = "keycloak", "", ""
    auth.role_mapping = {"engineering-admins": "admin", "readers": "viewer"}
    auth.allowed_email_domains, auth.require_group, auth.bootstrap_admin_email = [], "", ""
    auth.default_role, auth.sync_role_on_login = "member", True
    auth.session_idle_minutes, auth.session_max_hours = 30, 12
    app.state.sso = SsoService(transport=httpx.MockTransport(idp.handler), clock=clock)
    client.cookies.clear()
    yield type("Sso", (), {"idp": idp, "clock": clock, "auth": auth, "app": app})
    client.cookies.clear()
    for field in type(saved).model_fields:
        setattr(auth, field, getattr(saved, field))
    app.state.sso = saved_sso
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM sessions"))
        await conn.execute(text("DELETE FROM login_states"))
        await conn.execute(text("DELETE FROM audit_log WHERE action LIKE 'login_%' OR action IN ('logout', 'session_revoked')"))
        test_users = "SELECT id FROM users WHERE email LIKE '%@example.test' OR email LIKE '%@other.test'"
        await conn.execute(text(f"DELETE FROM project_members WHERE user_id IN ({test_users})"))
        await conn.execute(text("DELETE FROM users WHERE email LIKE '%@example.test' OR email LIKE '%@other.test'"))


async def _begin(client) -> dict:
    resp = await client.get("/api/auth/login", follow_redirects=False)
    assert resp.status_code == 302
    return {k: v[0] for k, v in parse_qs(urlsplit(resp.headers["location"]).query).items()}


async def _sign_in(client, sso, code="c1", **claims) -> httpx.Response:
    params = await _begin(client)
    sso.idp.grant(code, _nonce=params["nonce"], **claims)
    return await client.get(f"/api/auth/callback?code={code}&state={params['state']}", follow_redirects=False)


# --- the happy path ------------------------------------------------------------


async def test_config_tells_the_page_how_to_sign_in(client, sso) -> None:
    body = (await client.get("/api/auth/config")).json()
    assert body["sso_enabled"] is True and body["login_url"] == "/api/auth/login"
    assert body["provider_label"] == "Keycloak"


async def test_login_redirects_with_state_nonce_and_pkce(client, sso) -> None:
    params = await _begin(client)
    assert params["response_type"] == "code" and params["client_id"] == CLIENT_ID
    assert params["redirect_uri"] == f"{ORIGIN}/api/auth/callback"
    assert params["code_challenge_method"] == "S256" and len(params["code_challenge"]) >= 43
    assert "offline_access" not in params["scope"]
    assert len(params["state"]) >= 32 and params["state"] != params["nonce"]


async def test_sign_in_creates_user_and_session_cookie(client, sso, engine) -> None:
    resp = await _sign_in(client, sso)
    assert resp.status_code == 302 and resp.headers["location"] == "/"
    cookie = resp.headers["set-cookie"]
    assert cookie.startswith(f"{SESSION_COOKIE}=") and "HttpOnly" in cookie
    assert "SameSite=lax" in cookie and "Path=/" in cookie and "Secure" not in cookie  # plain http here
    # No token is left in the address the browser lands on.
    assert "code" not in resp.headers["location"] and "token" not in resp.headers["location"]

    me = await client.get("/api/me")            # the cookie alone
    assert me.status_code == 200 and me.json()["email"] == "alice@example.test"
    assert me.json()["role"] == "member"

    # The code exchange carried the client secret and the PKCE verifier.
    exchange = sso.idp.token_requests[-1]
    assert exchange["client_secret"] == "s3cr3t-for-tests" and len(exchange["code_verifier"]) >= 43

    async with engine.connect() as conn:
        stored = (await conn.execute(text("SELECT id FROM sessions"))).scalar_one()
        raw = client.cookies.get(SESSION_COOKIE)
        assert stored != raw and len(stored) == 64          # only the hash is stored
        audit = (await conn.execute(text(
            "SELECT details::text FROM audit_log WHERE action = 'login_success'"))).scalar_one()
        assert raw not in audit and "s3cr3t" not in audit


async def test_cookie_is_secure_behind_https(client, sso) -> None:
    params = await _begin(client)
    sso.idp.grant("c-https", _nonce=params["nonce"])
    resp = await client.get(f"/api/auth/callback?code=c-https&state={params['state']}",
                            headers={"X-Forwarded-Proto": "https"}, follow_redirects=False)
    assert "Secure" in resp.headers["set-cookie"]


# --- refusals --------------------------------------------------------------------


async def test_wrong_and_reused_state_are_refused(client, sso) -> None:
    params = await _begin(client)
    sso.idp.grant("c2", _nonce=params["nonce"])
    wrong = await client.get("/api/auth/callback?code=c2&state=not-the-state", follow_redirects=False)
    assert wrong.status_code == 403 and "set-cookie" not in wrong.headers

    first = await client.get(f"/api/auth/callback?code=c2&state={params['state']}", follow_redirects=False)
    assert first.status_code == 302
    sso.idp.grant("c3", _nonce=params["nonce"])
    again = await client.get(f"/api/auth/callback?code=c3&state={params['state']}", follow_redirects=False)
    assert again.status_code == 403


async def test_expired_state_is_refused(client, sso) -> None:
    params = await _begin(client)
    sso.idp.grant("c-late", _nonce=params["nonce"])
    sso.clock.advance(minutes=11)
    late = await client.get(f"/api/auth/callback?code=c-late&state={params['state']}", follow_redirects=False)
    assert late.status_code == 403


@pytest.mark.parametrize(
    "claims",
    [
        {"nonce": "someone-elses-nonce"},
        {"exp": int(time.time()) - 60},
        {"aud": "another-client"},
        {"iss": "https://evil.example.test"},
        {"_forged": True},
        {"email_verified": False},
    ],
    ids=["nonce", "expired", "audience", "issuer", "signature", "unverified-email"],
)
async def test_bad_id_tokens_are_refused(client, sso, engine, claims) -> None:
    resp = await _sign_in(client, sso, code="bad", **claims)
    assert resp.status_code == 403 and "set-cookie" not in resp.headers
    assert (await client.get("/api/me")).status_code == 401
    async with engine.connect() as conn:
        details = (await conn.execute(text(
            "SELECT details::text FROM audit_log WHERE action = 'login_failure' ORDER BY created_at DESC LIMIT 1"
        ))).scalar_one()
    assert "reason" in details and "@" not in details       # a reason code, never the address


async def test_domain_and_group_gates(client, sso) -> None:
    sso.auth.allowed_email_domains = ["example.test"]
    refused = await _sign_in(client, sso, code="d1", email="mallory@other.test")
    assert refused.status_code == 403 and "domain" in refused.text
    assert (await _sign_in(client, sso, code="d2")).status_code == 302
    client.cookies.clear()

    sso.auth.require_group = "nexus-users"
    assert (await _sign_in(client, sso, code="g1", groups=["someone-else"])).status_code == 403
    assert (await _sign_in(client, sso, code="g2", groups=["nexus-users"])).status_code == 302


# --- roles -----------------------------------------------------------------------


async def test_groups_map_to_roles(client, sso) -> None:
    await _sign_in(client, sso, code="r1", email="admin@example.test", groups=["engineering-admins", "readers"])
    assert (await client.get("/api/me")).json()["role"] == "admin"     # the highest match wins
    client.cookies.clear()
    await _sign_in(client, sso, code="r2", email="plain@example.test")
    assert (await client.get("/api/me")).json()["role"] == "member"    # default_role
    client.cookies.clear()
    # The mapping is applied again at the next sign-in.
    await _sign_in(client, sso, code="r3", email="admin@example.test", groups=["readers"])
    assert (await client.get("/api/me")).json()["role"] == "viewer"


async def test_bootstrap_admin_gets_admin_on_first_sign_in(client, sso) -> None:
    sso.auth.bootstrap_admin_email = "first@example.test"
    await _sign_in(client, sso, code="b1", email="first@example.test")
    assert (await client.get("/api/me")).json()["role"] == "admin"


async def test_bootstrap_admin_needs_a_verified_email(client, sso) -> None:
    # The provider does not assert the address as verified: no admin role.
    sso.auth.bootstrap_admin_email = "boot@example.test"
    await _sign_in(client, sso, code="b2", email="boot@example.test", email_verified=None)
    assert (await client.get("/api/me")).json()["role"] != "admin"


def test_role_mapping_is_a_pure_function() -> None:
    auth = type("A", (), {"groups_claim": "groups", "default_role": "viewer",
                           "role_mapping": {"a": "member", "b": "admin"}})
    assert mapped_role({"groups": ["a", "b"]}, auth) == "admin"
    assert mapped_role({"groups": "a"}, auth) == "member"
    assert mapped_role({}, auth) == "viewer"


# --- timeouts and revocation -------------------------------------------------------


async def test_idle_timeout_ends_the_session_and_activity_extends_it(client, sso) -> None:
    await _sign_in(client, sso, code="t1")
    sso.clock.advance(minutes=20)
    assert (await client.get("/api/me")).status_code == 200      # activity at 20 min...
    sso.clock.advance(minutes=20)
    assert (await client.get("/api/me")).status_code == 200      # ...so 40 min after sign-in is fine
    sso.clock.advance(minutes=31)
    assert (await client.get("/api/me")).status_code == 401      # 31 idle minutes is not


async def test_absolute_timeout_ends_the_session(client, sso) -> None:
    await _sign_in(client, sso, code="t2")
    for _ in range(25):                                           # active throughout
        sso.clock.advance(minutes=29)
        ok = await client.get("/api/me")
        if ok.status_code != 200:
            break
    assert ok.status_code == 401                                  # 12 hours passed regardless


async def test_logout_ends_the_session_and_points_at_the_provider(client, sso, engine) -> None:
    await _sign_in(client, sso, code="l1")
    token = client.cookies.get(SESSION_COOKIE)
    out = await client.post("/api/auth/logout", headers={"Origin": ORIGIN})
    assert out.status_code == 200 and out.json()["end_session_url"] == f"{ISSUER}/logout"
    replay = await client.get("/api/me", cookies={SESSION_COOKIE: token})
    assert replay.status_code == 401
    async with engine.connect() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM audit_log WHERE action = 'logout'"))).scalar_one() == 1


async def test_deleting_or_changing_a_user_revokes_their_sessions(client, sso, auth_headers) -> None:
    await _sign_in(client, sso, code="x1", email="leaver@example.test")
    me = (await client.get("/api/me")).json()
    token = client.cookies.get(SESSION_COOKIE)
    client.cookies.clear()

    sessions = (await client.get("/api/admin/sessions", headers=auth_headers)).json()
    assert [s["user"] for s in sessions] == ["leaver@example.test"] and len(sessions[0]["id"]) == 16

    changed = await client.patch(f"/api/users/{me['id']}", headers=auth_headers, json={"role": "viewer"})
    assert changed.status_code == 200
    assert (await client.get("/api/me", cookies={SESSION_COOKIE: token})).status_code == 401

    await _sign_in(client, sso, code="x2", email="leaver@example.test")
    token = client.cookies.get(SESSION_COOKIE)
    client.cookies.clear()
    assert (await client.delete(f"/api/users/{me['id']}", headers=auth_headers)).status_code == 204
    assert (await client.get("/api/me", cookies={SESSION_COOKIE: token})).status_code == 401


async def test_admin_can_revoke_one_session(client, sso, auth_headers) -> None:
    await _sign_in(client, sso, code="a1")
    token = client.cookies.get(SESSION_COOKIE)
    client.cookies.clear()
    sid = (await client.get("/api/admin/sessions", headers=auth_headers)).json()[0]["id"]
    assert (await client.delete(f"/api/admin/sessions/{sid}", headers=auth_headers)).status_code == 204
    assert (await client.get("/api/me", cookies={SESSION_COOKIE: token})).status_code == 401
    assert (await client.delete(f"/api/admin/sessions/{sid}", headers=auth_headers)).status_code == 404


# --- cross-site requests -------------------------------------------------------------


async def test_cookie_writes_must_come_from_our_own_origin(client, sso) -> None:
    await _sign_in(client, sso, code="o1")
    body = {"name": "Renamed"}
    assert (await client.put("/api/me", json=body, headers={"Origin": "https://evil.example"})).status_code == 403
    assert (await client.put("/api/me", json=body)).status_code == 403            # no Origin, no Referer
    assert (await client.put("/api/me", json=body, headers={"Origin": ORIGIN})).status_code == 200
    assert (await client.put("/api/me", json=body, headers={"Referer": f"{ORIGIN}/profile"})).status_code == 200
    assert (await client.get("/api/me", headers={"Origin": "https://evil.example"})).status_code == 200  # reads are fine


async def test_api_keys_are_unaffected(client, sso, auth_headers) -> None:
    client.cookies.clear()
    # No Origin header needed: a key is not something a browser attaches by itself.
    assert (await client.get("/api/me", headers=auth_headers)).status_code == 200
    assert (await client.get("/api/sources", headers={"Authorization": "Bearer nope"})).status_code == 401
