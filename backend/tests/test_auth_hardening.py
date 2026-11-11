"""API-key expiry, failed sign-in limiting, security headers (C16)."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

from app.api import ratelimit
from app.repositories.api_keys import key_lifetime_days


@pytest.fixture(autouse=True)
def fresh_counters():
    ratelimit._local_hits.clear()
    yield
    ratelimit._local_hits.clear()


@pytest.mark.parametrize(
    ("requested", "maximum", "expected"),
    [(None, 0, None), (30, 0, 30), (None, 180, 180), (30, 180, 30), (365, 180, 180), (0, 180, 180)],
)
def test_key_lifetime_is_the_shorter_of_request_and_policy(requested, maximum, expected) -> None:
    assert key_lifetime_days(requested, maximum) == expected


async def _create_key(client, auth_headers, **body) -> dict:
    resp = await client.post("/api/keys", headers=auth_headers, json={"name": "hardening", **body})
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_keys_without_a_maximum_do_not_expire(client, auth_headers) -> None:
    created = await _create_key(client, auth_headers)
    assert created["expires_at"] is None
    assert (await client.get("/api/me", headers={"DK-API-Key": created["key"]})).status_code == 200
    await client.delete(f"/api/keys/{created['id']}", headers=auth_headers)


async def test_an_expired_key_is_refused_and_its_use_audited_once(client, auth_headers, engine) -> None:
    created = await _create_key(client, auth_headers, expires_in_days=1)
    expires = datetime.fromisoformat(created["expires_at"])
    assert timedelta(hours=23) < expires - datetime.now(timezone.utc) <= timedelta(days=1)
    headers = {"DK-API-Key": created["key"]}
    assert (await client.get("/api/me", headers=headers)).status_code == 200

    listed = (await client.get("/api/keys", headers=auth_headers)).json()
    mine = next(k for k in listed if k["id"] == created["id"])
    assert mine["expires_at"] == created["expires_at"] and mine["last_used_at"] is not None

    # Two days later.
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE api_keys SET expires_at = now() - interval '1 day' WHERE id = :k"),
                           {"k": created["id"]})
    for _ in range(3):
        refused = await client.get("/api/me", headers=headers)
        assert refused.status_code == 401 and refused.json()["detail"] == "API key expired"
    async with engine.connect() as conn:
        audited = (await conn.execute(text(
            "SELECT count(*) FROM audit_log WHERE action = 'api_key_expired_use' AND resource = :r"),
            {"r": f"api_keys/{created['id']}"})).scalar_one()
    assert audited == 1
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM audit_log WHERE action = 'api_key_expired_use'"))
        await conn.execute(text("DELETE FROM api_keys WHERE id = :k"), {"k": created["id"]})


async def test_the_installation_maximum_caps_a_longer_request(client, auth_headers, monkeypatch) -> None:
    auth = client._transport.app.state.settings.auth
    monkeypatch.setattr(auth, "api_key_max_age_days", 180)
    capped = await _create_key(client, auth_headers, expires_in_days=3650)
    plain = await _create_key(client, auth_headers)
    now = datetime.now(timezone.utc)
    for created in (capped, plain):
        life = datetime.fromisoformat(created["expires_at"]) - now
        assert timedelta(days=179) < life <= timedelta(days=180)
        await client.delete(f"/api/keys/{created['id']}", headers=auth_headers)


async def test_repeated_failures_lock_the_address_out_until_the_window_passes(client, auth_headers, monkeypatch) -> None:
    address = {"X-Forwarded-For": "203.0.113.7"}
    for n in range(20):
        bad = await client.get("/api/me", headers={"DK-API-Key": f"dk_wrong_{n:04d}_xxxxxxxx", **address})
        assert bad.status_code == 401
    locked = await client.get("/api/me", headers={"DK-API-Key": "dk_wrong_9999_xxxxxxxx", **address})
    assert locked.status_code == 429 and int(locked.headers["Retry-After"]) == 600
    # A correct key from that address is refused too: success does not reset the counter.
    assert (await client.get("/api/me", headers={**auth_headers, **address})).status_code == 429
    # Someone else is unaffected.
    assert (await client.get("/api/me", headers={**auth_headers, "X-Forwarded-For": "198.51.100.9"})).status_code == 200

    # After the window the address works again.
    real = ratelimit.time.time
    monkeypatch.setattr(ratelimit.time, "time", lambda: real() + 601)
    assert (await client.get("/api/me", headers={**auth_headers, **address})).status_code == 200


async def test_guessing_one_key_prefix_from_many_addresses_is_limited_too(client) -> None:
    for n in range(20):
        await client.get("/api/me", headers={"DK-API-Key": "dk_abcdeXXXX" + str(n), "X-Forwarded-For": f"192.0.2.{n}"})
    locked = await client.get("/api/me", headers={"DK-API-Key": "dk_abcdeYYYY", "X-Forwarded-For": "192.0.2.200"})
    assert locked.status_code == 429


# --- headers cannot regress silently ------------------------------------------------

EXPECTED = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "strict-origin-when-cross-origin",
}


async def test_backend_responses_carry_the_security_headers(client) -> None:
    resp = await client.get("/api/health")
    for header, value in EXPECTED.items():
        assert resp.headers[header] == value
    assert "default-src" in resp.headers["content-security-policy"]
    assert resp.headers["permissions-policy"]
    assert "strict-transport-security" not in resp.headers
    secure = await client.get("/api/health", headers={"X-Forwarded-Proto": "https"})
    assert "max-age" in secure.headers["strict-transport-security"]


def test_frontend_declares_the_same_headers() -> None:
    config = (Path(__file__).resolve().parents[2] / "frontend" / "next.config.ts").read_text()
    for header, value in EXPECTED.items():
        pattern = rf'key:\s*"{re.escape(header)}",\s*value:\s*"{re.escape(value)}"'
        assert re.search(pattern, config, flags=re.IGNORECASE), f"next.config.ts lost {header}"
    assert re.search(r'key:\s*"Content-Security-Policy"', config)
    assert re.search(r'key:\s*"Permissions-Policy"', config)
    assert "frame-ancestors 'none'" in config
