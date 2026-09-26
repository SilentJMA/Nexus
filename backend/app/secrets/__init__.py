"""Secret handling — Fernet-backed vault for source credentials at rest.

See ``app.secrets.vault`` for the deep module; ``get_vault()`` returns the
process-wide singleton loaded from ``ENCRYPTION_KEY`` / ``ENCRYPTION_KEYS``
at startup.
"""

from app.secrets.vault import (
    SecretVault,
    SecretVaultUnavailable,
    decrypt_config,
    encrypt_config,
    get_vault,
    is_encrypted_marker,
    is_redacted_sentinel,
    load_vault_from_env,
    merge_config_for_update,
    redact_config,
    reuses_secret_at_new_endpoint,
    set_vault,
)

__all__ = [
    "SecretVault",
    "SecretVaultUnavailable",
    "decrypt_config",
    "encrypt_config",
    "get_vault",
    "is_encrypted_marker",
    "is_redacted_sentinel",
    "load_vault_from_env",
    "merge_config_for_update",
    "redact_config",
    "reuses_secret_at_new_endpoint",
    "set_vault",
]
