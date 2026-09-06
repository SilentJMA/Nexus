"""Bootstrap a default admin user and API key on first run.

Called from entrypoint.sh after migrations. Idempotent: does nothing when
users already exist. Prints the raw API key to stdout so it appears in
container logs — the only time the plaintext key is visible.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import secrets
import sys

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker


async def bootstrap() -> None:
    db_url = os.environ.get(
        "CK_DATABASE_URL",
        os.environ.get(
            "DATABASE_URL",
            "postgresql+asyncpg://ck_user:ck_password@localhost:5432/nexus",
        ),
    )
    engine = create_async_engine(db_url)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as session:
        result = await session.execute(sa.text("SELECT count(*) FROM users"))
        count = result.scalar_one()

        if count > 0:
            print("[bootstrap] Users table is not empty — skipping bootstrap.")
            await engine.dispose()
            return

        user_id = secrets.token_hex(16)
        user_uuid = f"{user_id[:8]}-{user_id[8:12]}-{user_id[12:16]}-{user_id[16:20]}-{user_id[20:]}"
        email = "admin@nexus.local"
        name = "Admin"

        await session.execute(
            sa.text(
                "INSERT INTO users (id, email, name, role) "
                "VALUES (:id, :email, :name, 'admin')"
            ),
            {"id": user_uuid, "email": email, "name": name},
        )

        raw_key = f"dk_{secrets.token_urlsafe(32)}"
        key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
        key_prefix = raw_key[:8] + "..."

        key_id = secrets.token_hex(16)
        key_uuid = f"{key_id[:8]}-{key_id[8:12]}-{key_id[12:16]}-{key_id[16:20]}-{key_id[20:]}"

        await session.execute(
            sa.text(
                "INSERT INTO api_keys (id, user_id, name, key_hash, key_prefix) "
                "VALUES (:id, :user_id, :name, :key_hash, :key_prefix)"
            ),
            {
                "id": key_uuid,
                "user_id": user_uuid,
                "name": "Default Admin Key",
                "key_hash": key_hash,
                "key_prefix": key_prefix,
            },
        )

        await session.commit()

        print("")
        print("=" * 68)
        print("  NEXUS FIRST-RUN BOOTSTRAP")
        print("=" * 68)
        print(f"  Admin user created:  {email}")
        print(f"  API key:             {raw_key}")
        print("")
        print("  Paste this key into the Nexus setup page, or set it")
        print("  in your browser at: Profile → API Keys")
        print("")
        print("  ⚠  This key is shown only once. Save it now.")
        print("=" * 68)
        print("")

    await engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(bootstrap())
    except Exception as exc:
        print(f"[bootstrap] Warning: {exc}", file=sys.stderr)
        sys.exit(0)
