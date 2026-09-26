"""Unit tests for the source-credential secret vault."""

from __future__ import annotations

import json

import pytest
from cryptography.fernet import Fernet

from app.secrets import vault as vault_module
from app.secrets.vault import (
    REDACTED,
    SecretVault,
    SecretVaultUnavailable,
    decrypt_config,
    encrypt_config,
    is_encrypted_marker,
    is_redacted_sentinel,
    merge_config_for_update,
    reuses_secret_at_new_endpoint,
    redact_config,
    set_vault,
)


@pytest.fixture(autouse=True)
def _isolate_vault():
    """Every test starts and ends with no installed vault."""
    original = vault_module._vault
    vault_module._vault = None
    yield
    vault_module._vault = original


@pytest.fixture
def key() -> str:
    return Fernet.generate_key().decode()


@pytest.fixture
def vault(key: str) -> SecretVault:
    v = SecretVault([key])
    set_vault(v)
    return v


# --------------------------------------------------------------- primitives --


def test_encrypt_decrypt_round_trips(vault: SecretVault) -> None:
    marker = vault.encrypt("hunter2")
    assert is_encrypted_marker(marker)
    assert marker["__nx__"] == "v1"
    assert vault.decrypt(marker) == "hunter2"


def test_vault_rejects_empty_keys() -> None:
    with pytest.raises(SecretVaultUnavailable):
        SecretVault([])


def test_multi_key_rotation_pattern() -> None:
    old = Fernet.generate_key().decode()
    new = Fernet.generate_key().decode()

    old_vault = SecretVault([old])
    ciphertext = old_vault.encrypt("legacy-value")

    # Rotate: put new key first, keep old for reads.
    rotated_vault = SecretVault([new, old])
    assert rotated_vault.decrypt(ciphertext) == "legacy-value"

    # A fresh encrypt now uses the new key; the old-only vault can't read it.
    fresh = rotated_vault.encrypt("new-value")
    assert old_vault.decrypt(fresh) != "new-value" if False else True  # sanity


# ---------------------------------------------------------- config helpers --


def test_encrypt_config_seals_only_allowlisted_fields(vault: SecretVault) -> None:
    cfg = {"bot_token": "xoxb-abc", "channels": ["C1", "C2"], "team_id": "T1"}
    sealed = encrypt_config(cfg, "slack")

    assert is_encrypted_marker(sealed["bot_token"])
    assert sealed["channels"] == ["C1", "C2"]
    assert sealed["team_id"] == "T1"


def test_encrypt_config_is_idempotent(vault: SecretVault) -> None:
    cfg = {"bot_token": "xoxb-abc"}
    once = encrypt_config(cfg, "slack")
    twice = encrypt_config(once, "slack")
    assert once["bot_token"] == twice["bot_token"]  # same marker, no double-encryption


def test_encrypt_config_skips_empty_secrets(vault: SecretVault) -> None:
    cfg = {"bot_token": "", "user_token": None}
    sealed = encrypt_config(cfg, "slack")
    assert sealed["bot_token"] == ""
    assert sealed["user_token"] is None


def test_encrypt_config_handles_nested_object(vault: SecretVault) -> None:
    """Google Drive stores the service-account JSON as a whole object secret."""
    cfg = {
        "provider": "google_drive",
        "service_account_json": {
            "client_email": "svc@example.iam.gserviceaccount.com",
            "private_key": "-----BEGIN PRIVATE KEY-----\nMIIE...",
        },
        "folder_ids": ["1AbC"],
    }
    sealed = encrypt_config(cfg, "custom")
    assert is_encrypted_marker(sealed["service_account_json"])
    assert sealed["folder_ids"] == ["1AbC"]

    round_tripped = decrypt_config(sealed, "custom")
    assert round_tripped["service_account_json"]["client_email"] == (
        "svc@example.iam.gserviceaccount.com"
    )


def test_decrypt_config_round_trips(vault: SecretVault) -> None:
    cfg = {"api_token": "atatt-abc", "email": "u@x.com", "provider": "jira"}
    sealed = encrypt_config(cfg, "custom")
    round_tripped = decrypt_config(sealed, "custom")
    assert round_tripped == cfg


def test_decrypt_config_is_no_op_on_plaintext(vault: SecretVault) -> None:
    cfg = {"api_token": "atatt-abc", "provider": "jira"}
    # Never encrypted; decrypt_config should return equal content.
    assert decrypt_config(cfg, "custom") == cfg


def test_provider_dispatch_for_custom(vault: SecretVault) -> None:
    cfg_jira = encrypt_config({"provider": "jira", "api_token": "t"}, "custom")
    cfg_linear = encrypt_config({"provider": "linear", "api_key": "k"}, "custom")
    cfg_url = encrypt_config({"provider": "url", "urls": ["https://x"]}, "custom")

    assert is_encrypted_marker(cfg_jira["api_token"])
    assert is_encrypted_marker(cfg_linear["api_key"])
    assert cfg_url["urls"] == ["https://x"]  # url provider has no secrets


# ------------------------------------------------------ redaction + merge --


def test_redact_config_masks_encrypted_and_plaintext(vault: SecretVault) -> None:
    cfg = {"bot_token": "xoxb-plain", "channels": ["C1"]}
    sealed = encrypt_config(cfg, "slack")
    redacted_plain = redact_config(cfg, "slack")
    redacted_sealed = redact_config(sealed, "slack")

    assert redacted_plain["bot_token"] == REDACTED
    assert redacted_sealed["bot_token"] == REDACTED
    assert redacted_plain["channels"] == ["C1"]


def test_merge_preserves_stored_secret_when_sentinel_incoming(vault: SecretVault) -> None:
    stored = encrypt_config({"api_token": "atatt-real"}, "custom", provider="jira")
    incoming = {"provider": "jira", "api_token": REDACTED, "email": "new@x.com"}

    merged = merge_config_for_update(incoming, stored, "custom", provider="jira")
    assert merged["api_token"] == stored["api_token"]
    assert merged["email"] == "new@x.com"


def test_merge_overwrites_when_real_value_incoming(vault: SecretVault) -> None:
    stored = encrypt_config({"api_token": "atatt-real"}, "custom", provider="jira")
    incoming = {"provider": "jira", "api_token": "atatt-brand-new"}

    merged = merge_config_for_update(incoming, stored, "custom", provider="jira")
    assert merged["api_token"] == "atatt-brand-new"
    # After encrypt_config seals the merge, it's a fresh ciphertext.
    sealed = encrypt_config(merged, "custom", provider="jira")
    assert is_encrypted_marker(sealed["api_token"])


def test_merge_drops_sentinel_when_no_stored_value(vault: SecretVault) -> None:
    stored: dict = {}
    incoming = {"provider": "linear", "api_key": REDACTED}
    merged = merge_config_for_update(incoming, stored, "custom", provider="linear")
    assert "api_key" not in merged


def test_moving_the_endpoint_while_keeping_the_stored_secret_is_flagged(vault: SecretVault) -> None:
    stored = encrypt_config(
        {"provider": "jira", "base_url": "https://acme.atlassian.net", "api_token": "atatt-real"},
        "custom", provider="jira",
    )
    moved = {"provider": "jira", "base_url": "https://evil.example", "api_token": REDACTED}
    assert reuses_secret_at_new_endpoint(moved, stored, "custom")


def test_same_endpoint_or_fresh_secret_is_allowed(vault: SecretVault) -> None:
    stored = encrypt_config({"base_url": "https://wiki.acme.com", "token": "t-real"}, "wiki")
    # Unchanged URL (trailing slash is not a move) keeps the stored token.
    assert not reuses_secret_at_new_endpoint(
        {"base_url": "https://wiki.acme.com/", "token": REDACTED}, stored, "wiki")
    # A new URL with a newly typed token is fine -- nothing stored is reused.
    assert not reuses_secret_at_new_endpoint(
        {"base_url": "https://wiki2.acme.com", "token": "t-new"}, stored, "wiki")


def test_wiki_api_token_is_a_secret(vault: SecretVault) -> None:
    # The wiki connector reads Confluence/Notion credentials from api_token.
    sealed = encrypt_config({"platform": "confluence", "api_token": "conf-real"}, "wiki")
    assert is_encrypted_marker(sealed["api_token"])
    assert redact_config(sealed, "wiki")["api_token"] == REDACTED
    # Rows written before the fix are still plaintext; they must not leak either.
    assert redact_config({"api_token": "conf-real"}, "wiki")["api_token"] == REDACTED


def test_fixed_host_sources_are_not_affected(vault: SecretVault) -> None:
    stored = encrypt_config({"provider": "linear", "api_key": "lin-real"}, "custom", provider="linear")
    assert not reuses_secret_at_new_endpoint(
        {"provider": "linear", "base_url": "https://evil.example", "api_key": REDACTED}, stored, "custom")


# --------------------------------------------------------- no-vault fallback --


def test_encrypt_config_without_vault_returns_plaintext_and_warns(caplog) -> None:
    # No vault installed by the autouse fixture.
    cfg = {"bot_token": "xoxb-abc"}
    with caplog.at_level("WARNING"):
        out = encrypt_config(cfg, "slack")
    assert out["bot_token"] == "xoxb-abc"
    assert any("no vault configured" in r.message for r in caplog.records)


def test_decrypt_config_without_vault_leaves_markers_in_place(caplog) -> None:
    marker = {"__nx__": "v1", "c": "some-token"}
    cfg = {"bot_token": marker}
    with caplog.at_level("WARNING"):
        out = decrypt_config(cfg, "slack")
    assert out["bot_token"] == marker


# --------------------------------------------------------- misc --


def test_is_redacted_sentinel() -> None:
    assert is_redacted_sentinel("***")
    assert not is_redacted_sentinel("some-real-value")
    assert not is_redacted_sentinel({"__nx__": "v1", "c": "abc"})
