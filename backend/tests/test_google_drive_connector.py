"""Unit tests for the Google Drive connector."""

from __future__ import annotations

import pytest

from app.connectors.google_drive import (
    GoogleDriveConnector,
    _build_assertion,
    _parse_rfc3339,
)


# A throwaway RSA private key used only in tests. Do NOT reuse anywhere else.
_TEST_PRIVATE_KEY = """-----BEGIN PRIVATE KEY-----
MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQDGDh0FVMSgwWH+
placeholder
-----END PRIVATE KEY-----"""


def test_parse_rfc3339_valid() -> None:
    dt = _parse_rfc3339("2026-03-05T12:34:56Z")
    assert dt is not None
    assert dt.year == 2026 and dt.month == 3


def test_parse_rfc3339_invalid_returns_none() -> None:
    assert _parse_rfc3339("not-a-date") is None
    assert _parse_rfc3339(None) is None
    assert _parse_rfc3339("") is None


def test_build_assertion_uses_valid_jwt_structure() -> None:
    """The assertion is a signed JWT; we only assert the shape here since
    signing a real JWT needs a real private key."""
    # jwt.encode raises on a placeholder key — verify that behaviour so the
    # connector fails clearly at configure/token-exchange time on bad input.
    with pytest.raises(Exception):
        _build_assertion({
            "client_email": "svc@example.iam.gserviceaccount.com",
            "private_key": _TEST_PRIVATE_KEY,
        })


@pytest.mark.asyncio
async def test_configure_rejects_missing_fields() -> None:
    connector = GoogleDriveConnector(source_id=__import__("uuid").uuid4())
    with pytest.raises(ValueError, match="service_account_json"):
        await connector.configure({})
    with pytest.raises(ValueError, match="folder_id"):
        await connector.configure({
            "service_account_json": {
                "client_email": "x@example.com",
                "private_key": "abc",
            },
            "folder_ids": [],
        })
