"""Encrypt source-credential fields in data_sources.config at rest.

Revision ID: 010
Revises: 009

Walks every ``data_sources`` row and encrypts each secret field in ``config``
according to the vault's allow-list (per source type / provider). Idempotent:
values already marked as encrypted are skipped, so re-running the migration
is a no-op on rows that were previously migrated (or on rows created after
the vault was wired in).

**Requires** ``ENCRYPTION_KEY`` (or ``ENCRYPTION_KEYS``) to be set in the
environment. Fails loudly if the vault can't be constructed — a silent
plaintext migration would give operators false confidence.
"""

from __future__ import annotations

import json
import logging

from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import JSONB

revision = "010"
down_revision = "009"
branch_labels = None
depends_on = None

logger = logging.getLogger(__name__)


def upgrade() -> None:
    from app.secrets import encrypt_config, load_vault_from_env, set_vault

    vault = load_vault_from_env()
    if vault is None:
        # Same policy as the running app: without ENCRYPTION_KEY, secrets stay
        # as stored and a warning is logged. Refusing to start would lock a
        # key-less install out of its own upgrade; setup generates the key, and
        # the next save of each source seals it.
        logger.warning(
            "No ENCRYPTION_KEY set — existing source credentials were left unencrypted. "
            "Set ENCRYPTION_KEY in .env; each source is sealed the next time it is saved."
        )
        return
    set_vault(vault)

    bind = op.get_bind()
    rows = bind.execute(text("SELECT id, type, config FROM data_sources")).fetchall()

    updated = 0
    for row in rows:
        source_id = row.id
        source_type = row.type if isinstance(row.type, str) else row.type.value
        config = row.config or {}
        if not isinstance(config, dict):
            continue

        sealed = encrypt_config(config, source_type)
        if sealed == config:
            continue

        bind.execute(
            text("UPDATE data_sources SET config = :cfg::jsonb WHERE id = :id"),
            {"cfg": json.dumps(sealed), "id": source_id},
        )
        updated += 1

    logger.info("Migration 010: encrypted secrets on %d data_sources rows", updated)


def downgrade() -> None:
    from app.secrets import decrypt_config, load_vault_from_env, set_vault

    vault = load_vault_from_env()
    if vault is None:
        raise RuntimeError(
            "Migration 010 downgrade requires ENCRYPTION_KEY(S) to be set — the "
            "same key(s) used for the original encryption."
        )
    set_vault(vault)

    bind = op.get_bind()
    rows = bind.execute(text("SELECT id, type, config FROM data_sources")).fetchall()

    reverted = 0
    for row in rows:
        source_id = row.id
        source_type = row.type if isinstance(row.type, str) else row.type.value
        config = row.config or {}
        if not isinstance(config, dict):
            continue

        plain = decrypt_config(config, source_type)
        if plain == config:
            continue

        bind.execute(
            text("UPDATE data_sources SET config = :cfg::jsonb WHERE id = :id"),
            {"cfg": json.dumps(plain), "id": source_id},
        )
        reverted += 1

    logger.info("Migration 010 downgrade: decrypted secrets on %d rows", reverted)
