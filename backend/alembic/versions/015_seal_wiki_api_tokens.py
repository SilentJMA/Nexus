"""Seal wiki (Confluence / Notion) API tokens that were stored in plaintext.

Revision ID: 015
Revises: 014

Migration 010 encrypted source credentials using a per-type allow-list. The
wiki entry listed ``token`` / ``api_key`` but the connector reads
``api_token``, so that field was neither encrypted at rest nor redacted in
API responses. The allow-list is fixed; this re-runs the (idempotent) seal
over existing wiki rows. Without ENCRYPTION_KEY there is nothing to seal
with — the migration logs and moves on, exactly like the runtime path.
"""

from __future__ import annotations

import json
import logging

from alembic import op
from sqlalchemy import text

revision = "015"
down_revision = "014"
branch_labels = None
depends_on = None

logger = logging.getLogger(__name__)


def upgrade() -> None:
    from app.secrets import encrypt_config, load_vault_from_env, set_vault

    vault = load_vault_from_env()
    if vault is None:
        logger.warning("Migration 015: no ENCRYPTION_KEY — wiki api_token values left as stored")
        return
    set_vault(vault)

    bind = op.get_bind()
    rows = bind.execute(text("SELECT id, config FROM data_sources WHERE type = 'wiki'")).fetchall()
    updated = 0
    for row in rows:
        config = row.config or {}
        if not isinstance(config, dict):
            continue
        sealed = encrypt_config(config, "wiki")
        if sealed == config:
            continue
        bind.execute(
            text("UPDATE data_sources SET config = CAST(:cfg AS jsonb) WHERE id = :id"),
            {"cfg": json.dumps(sealed), "id": row.id},
        )
        updated += 1
    logger.info("Migration 015: sealed api_token on %d wiki sources", updated)


def downgrade() -> None:
    # Leaving the values encrypted is correct under the previous revision too:
    # decrypt_config is driven by the same allow-list the app ships with.
    pass
