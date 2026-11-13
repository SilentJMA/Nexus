"""Regression tests for the security hardening fixes."""

from __future__ import annotations

import io
import zipfile

import pytest

from app.ingest.document_parser import (
    DocumentParser,
    UnsafeArchiveError,
    check_office_archive,
)
from app.sso import LoginError, check_identity_claims


def _docx_with(payload: bytes, path) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", payload)
    path.write_bytes(buf.getvalue())


def test_office_zip_bomb_is_refused_before_parsing(tmp_path) -> None:
    bomb = tmp_path / "bomb.docx"
    _docx_with(b"a" * (20 * 1024 * 1024), bomb)  # ~20 KB on disk, 20 MB inside
    with pytest.raises(UnsafeArchiveError):
        check_office_archive(bomb)
    with pytest.raises(UnsafeArchiveError):
        DocumentParser().parse(bomb)


def test_ordinary_office_archive_passes(tmp_path) -> None:
    ok = tmp_path / "ok.docx"
    _docx_with(b"<w:document>hello world</w:document>", ok)
    check_office_archive(ok)


class _Auth:
    allowed_email_domains = ["example.test"]
    groups_claim = "groups"
    require_group = "staff"


@pytest.mark.parametrize("claims, reason", [
    ({"sub": "s", "email": "a@example.test", "email_verified": False, "groups": ["staff"]}, "email_not_verified"),
    ({"sub": "s", "email": "a@other.test", "groups": ["staff"]}, "domain_not_allowed"),
    ({"sub": "s", "email": "a@example.test", "groups": []}, "group_required"),
])
def test_identity_gates_apply_to_every_oidc_path(claims, reason) -> None:
    with pytest.raises(LoginError) as exc:
        check_identity_claims(claims, _Auth())
    assert exc.value.reason == reason


async def test_test_connection_will_not_send_stored_secret_elsewhere(client, auth_headers) -> None:
    created = await client.post("/api/sources", headers=auth_headers, json={
        "name": "Secret wiki", "type": "wiki",
        "config": {"base_url": "https://wiki.example.test", "api_token": "real-token"},
    })
    assert created.status_code == 201
    sid = created.json()["id"]
    try:
        resp = await client.post("/api/sources/test-connection", headers=auth_headers, json={
            "type": "wiki", "source_id": sid,
            "config": {"base_url": "https://attacker.example.test", "api_token": "***"},
        })
        assert resp.status_code == 400
        assert "re-enter" in resp.text
    finally:
        await client.delete(f"/api/sources/{sid}", headers=auth_headers)


async def test_sso_callback_from_another_browser_is_refused(client) -> None:

    # A callback without the browser-bound state cookie never signs anyone in.
    client.cookies.clear()
    resp = await client.get("/api/auth/callback?code=x&state=y", follow_redirects=False)
    assert "nexus_session=" not in resp.headers.get("set-cookie", "")
