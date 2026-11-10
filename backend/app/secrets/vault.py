"""Fernet-backed vault for source credentials at rest.

Deep module behind a small interface. Callers hand it a config dict and a
``(source_type, provider)`` pair; it walks the allow-list for that pair and
encrypts / decrypts / redacts the secret fields. Non-secret fields are left
untouched so the JSONB stays inspectable.

Encrypted values are wrapped as::

    {"__nx__": "v1", "c": "<Fernet ciphertext>"}

The ``__nx__`` marker is a versioned discriminator, so we can migrate the
encoding later without a re-encrypt sweep. Idempotent: encrypting an
already-encrypted value is a no-op, and decrypting a plaintext value is
a no-op — the migration data path relies on this.

Key rotation
------------
Reads ``ENCRYPTION_KEYS`` (comma-separated) if present, falling back to
``ENCRYPTION_KEY``. The vault decrypts with any listed key and always
encrypts with the first one — the standard ``MultiFernet`` rotation
pattern. To rotate: prepend a new key, run a re-encrypt sweep (or wait for
natural writes), then drop the old key.
"""

from __future__ import annotations

import logging
import os
from copy import deepcopy
from typing import Any

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

logger = logging.getLogger(__name__)

MARKER_KEY = "__nx__"
MARKER_VALUE_V1 = "v1"
CIPHERTEXT_KEY = "c"

REDACTED = "***"


class SecretVaultUnavailable(RuntimeError):
    """Raised when the vault is asked to encrypt/decrypt without a key configured."""


# ---------------------------------------------------------------------------
# Allow-list — which fields in ``data_sources.config`` are secrets, per
# ``(source_type, provider)``. ``provider`` is ``None`` for source types where
# only one connector exists (slack, code, wiki); for ``custom`` it dispatches
# on ``config.provider``.
# ---------------------------------------------------------------------------

SECRET_FIELDS: dict[tuple[str, str | None], frozenset[str]] = {
    ("slack", None): frozenset({"bot_token", "user_token"}),
    ("code", None): frozenset({"token"}),
    # api_token is the field WikiConnector actually reads (Confluence / Notion);
    # token and api_key are accepted aliases.
    ("wiki", None): frozenset({"api_token", "token", "api_key"}),
    ("custom", "url"): frozenset(),
    ("custom", "google_drive"): frozenset({"service_account_json"}),
    ("custom", "jira"): frozenset({"api_token"}),
    ("custom", "linear"): frozenset({"api_key"}),
}


# Fields that decide where a source's credential is sent. Only sources whose
# server is operator-supplied appear here; the rest talk to fixed SaaS hosts.
ENDPOINT_FIELDS: dict[tuple[str, str | None], frozenset[str]] = {
    ("wiki", None): frozenset({"base_url"}),
    ("custom", "jira"): frozenset({"base_url"}),
}


def _fields_for(
    source_type: str,
    provider: str | None,
    table: dict[tuple[str, str | None], frozenset[str]] = SECRET_FIELDS,
) -> frozenset[str]:
    if source_type == "custom":
        return table.get(("custom", provider or "url"), frozenset())
    return table.get((source_type, None), frozenset())


def _normalize_endpoint(value: Any) -> str:
    return str(value or "").strip().rstrip("/")


def reuses_secret_at_new_endpoint(
    incoming: dict,
    existing: dict,
    source_type: str,
    provider: str | None = None,
) -> bool:
    """Would this update send a *stored* secret to a *different* server?

    Keeping a secret via the redaction sentinel is only safe while the endpoint
    it authenticates against is unchanged; otherwise anyone who may edit the
    source could repoint it at their own host and harvest the credential on the
    next sync. Callers should demand the secret be re-entered instead.
    """
    provider = provider or _provider_of(source_type, incoming)
    endpoints = _fields_for(source_type, provider, ENDPOINT_FIELDS)
    moved = any(
        key in incoming
        and _normalize_endpoint(incoming[key]) != _normalize_endpoint((existing or {}).get(key))
        for key in endpoints
    )
    if not moved:
        return False
    return any(
        is_redacted_sentinel(incoming.get(key)) and (existing or {}).get(key) is not None
        for key in _fields_for(source_type, provider)
    )


def is_encrypted_marker(value: Any) -> bool:
    """Cheap check: does this value look like a vault-encrypted marker?"""
    return (
        isinstance(value, dict)
        and value.get(MARKER_KEY) == MARKER_VALUE_V1
        and isinstance(value.get(CIPHERTEXT_KEY), str)
    )


class SecretVault:
    """Fernet-backed encrypt/decrypt for individual string values.

    Constructed once at process start with one or more keys; every subsequent
    encrypt/decrypt round-trips through the shared instance.
    """

    def __init__(self, keys: list[str]) -> None:
        if not keys:
            raise SecretVaultUnavailable(
                "SecretVault requires at least one Fernet key"
            )
        fernets = [Fernet(k.encode() if isinstance(k, str) else k) for k in keys]
        self._multi = MultiFernet(fernets)

    def encrypt(self, plaintext: str) -> dict[str, str]:
        """Encrypt a plaintext string. Returns the versioned marker dict."""
        token = self._multi.encrypt(plaintext.encode("utf-8")).decode("ascii")
        return {MARKER_KEY: MARKER_VALUE_V1, CIPHERTEXT_KEY: token}

    def decrypt(self, marker: dict[str, Any]) -> str:
        """Decrypt a marker back to plaintext. Raises on invalid token."""
        if not is_encrypted_marker(marker):
            raise InvalidToken("Not a vault-encrypted marker")
        return self._multi.decrypt(marker[CIPHERTEXT_KEY].encode("ascii")).decode("utf-8")


# ---------------------------------------------------------------------------
# Process-wide singleton
# ---------------------------------------------------------------------------

_vault: SecretVault | None = None


def set_vault(vault: SecretVault | None) -> None:
    """Install (or clear) the process-wide vault. Called at app startup."""
    global _vault
    _vault = vault


def get_vault() -> SecretVault:
    """Return the installed vault. Raises if none is configured."""
    if _vault is None:
        raise SecretVaultUnavailable(
            "No secret vault configured. Set ENCRYPTION_KEY (or ENCRYPTION_KEYS) "
            "and call set_vault() at startup."
        )
    return _vault


def load_vault_from_env() -> SecretVault | None:
    """Construct a SecretVault from ENCRYPTION_KEYS / ENCRYPTION_KEY.

    Returns None (with a warning log) if neither is set — the app boots, but
    encrypt/decrypt raise ``SecretVaultUnavailable`` on first use. This keeps
    the local-dev / test path unblocked while surfacing the misconfiguration.
    """
    raw_multi = os.environ.get("ENCRYPTION_KEYS", "").strip()
    if raw_multi:
        keys = [k.strip() for k in raw_multi.split(",") if k.strip()]
    else:
        single = os.environ.get("ENCRYPTION_KEY", "").strip()
        keys = [single] if single else []

    if not keys:
        logger.warning(
            "No ENCRYPTION_KEY(S) configured — source-credential encryption is disabled. "
            "Set ENCRYPTION_KEY in .env before deploying to production."
        )
        return None

    try:
        return SecretVault(keys)
    except Exception:
        logger.exception("Failed to construct SecretVault from environment")
        return None


# ---------------------------------------------------------------------------
# Config-dict helpers — the per-request working surface
# ---------------------------------------------------------------------------

def _provider_of(source_type: str, config: dict) -> str | None:
    if source_type != "custom":
        return None
    return str(config.get("provider") or "url")


def _stringify_for_encrypt(value: Any) -> str:
    """Coerce a secret value to string for encryption.

    Some connectors (Google Drive) store a JSON object as the secret; we
    encode nested structures as JSON so decrypt can round-trip back.
    """
    if isinstance(value, str):
        return value
    import json
    return json.dumps(value, separators=(",", ":"))


def _restore_after_decrypt(plaintext: str, original_value_type: str) -> Any:
    """Restore a decrypted plaintext to its original shape.

    We don't store the original type alongside the ciphertext (that would
    grow the marker). Instead we try JSON-decoding first; anything that
    parses as a dict/list comes back as one, anything else stays a string.
    """
    import json
    stripped = plaintext.strip()
    if stripped.startswith(("{", "[")):
        try:
            return json.loads(plaintext)
        except json.JSONDecodeError:
            pass
    return plaintext


def encrypt_config(config: dict, source_type: str, provider: str | None = None) -> dict:
    """Return a copy of ``config`` with every secret field encrypted.

    Fields already marked as encrypted are left alone (idempotent — safe to
    call in a data migration). Fields absent from the allow-list pass through
    untouched, keeping non-secret keys inspectable.

    If no vault is configured (no ``ENCRYPTION_KEY`` set), returns the config
    unchanged and logs a one-line warning. This keeps local development
    unblocked; production installs must set the key.
    """
    fields = _fields_for(source_type, provider or _provider_of(source_type, config))
    if not fields:
        return deepcopy(config)

    if _vault is None:
        if any(key in config and config[key] not in (None, "", {}, []) for key in fields):
            logger.warning(
                "encrypt_config: no vault configured — %s secrets stored in plaintext. "
                "Set ENCRYPTION_KEY in .env.", source_type,
            )
        return deepcopy(config)

    out = deepcopy(config)
    for key in fields:
        if key not in out:
            continue
        value = out[key]
        if value in (None, "", {}, []):
            continue
        if is_encrypted_marker(value):
            continue
        out[key] = _vault.encrypt(_stringify_for_encrypt(value))
    return out


def decrypt_config(config: dict, source_type: str, provider: str | None = None) -> dict:
    """Return a copy of ``config`` with every secret field decrypted.

    Non-secret fields are left alone. Fields that aren't marker-shaped are
    also left alone (they're already plaintext — the migration hasn't run
    over this row yet, or it's a test fixture).
    """
    fields = _fields_for(source_type, provider or _provider_of(source_type, config))
    if not fields:
        return deepcopy(config)

    out = deepcopy(config)
    if not any(key in out and is_encrypted_marker(out[key]) for key in fields):
        return out

    if _vault is None:
        logger.warning(
            "decrypt_config: encrypted secrets present but no vault configured; "
            "returning ciphered markers to the caller (source_type=%s)", source_type,
        )
        return out

    vault = _vault
    for key in fields:
        marker = out.get(key)
        if not is_encrypted_marker(marker):
            continue
        try:
            plaintext = vault.decrypt(marker)
        except InvalidToken:
            logger.warning(
                "SecretVault: failed to decrypt %s.%s (invalid token); "
                "keeping ciphered marker in place",
                source_type, key,
            )
            continue
        out[key] = _restore_after_decrypt(plaintext, key)
    return out


def redact_config(config: dict, source_type: str, provider: str | None = None) -> dict:
    """Return a copy of ``config`` with secret fields replaced by ``"***"``.

    Used for API responses that echo a source's config to the frontend — the
    UI receives ``"***"`` for every encrypted or plaintext secret. An update
    that keeps a secret unchanged sends ``"***"`` back; the update repository
    detects the sentinel and preserves the stored ciphertext.
    """
    fields = _fields_for(source_type, provider or _provider_of(source_type, config))
    if not fields:
        return deepcopy(config)

    out = deepcopy(config)
    for key in fields:
        value = out.get(key)
        if value in (None, "", {}, []):
            continue
        # Redact both plaintext and encrypted markers uniformly.
        out[key] = REDACTED
    return out


def is_redacted_sentinel(value: Any) -> bool:
    """Was this field sent back to us as the redaction sentinel?"""
    return value == REDACTED


def merge_config_for_update(
    incoming: dict,
    existing_encrypted: dict,
    source_type: str,
    provider: str | None = None,
) -> dict:
    """Merge an incoming update with the stored encrypted config.

    An incoming field equal to the redaction sentinel means "keep the stored
    value" — copy the encrypted marker across untouched. Any other incoming
    value is passed on for encrypt_config to seal.

    Callers pipeline: ``encrypt_config(merge_config_for_update(incoming, existing, …), …)``.
    """
    merged = deepcopy(incoming)
    fields = _fields_for(source_type, provider or _provider_of(source_type, merged))
    for key in fields:
        if key not in merged:
            continue
        if is_redacted_sentinel(merged[key]):
            stored = existing_encrypted.get(key) if existing_encrypted else None
            if stored is not None:
                merged[key] = stored
            else:
                # No stored value to fall back to — drop the field so the
                # connector's own validation flags it (rather than trying to
                # encrypt the sentinel string).
                merged.pop(key, None)
    return merged
