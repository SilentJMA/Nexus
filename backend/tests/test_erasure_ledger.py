"""Erasure ledger and the restore procedure (C13)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import erasure_ledger
from app.config import Settings
from tests.conftest import DB_URL


async def _add_user(engine, email: str) -> uuid.UUID:
    uid = uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(text("INSERT INTO users (id, email, name, role) VALUES (:u, :e, 'Ledger', 'member')"),
                           {"u": uid, "e": email})
        cid = uuid.uuid4()
        await conn.execute(text("INSERT INTO conversations (id, user_id, title, project_ids) VALUES (:c, :u, 'ledger chat', '[]'::jsonb)"),
                           {"c": cid, "u": uid})
        await conn.execute(text("INSERT INTO conversation_messages (id, conversation_id, role, content, citations) VALUES (gen_random_uuid(), :c, 'user', 'ledger question', '[]'::jsonb)"),
                           {"c": cid})
    return uid


async def test_erasure_writes_the_ledger_and_the_file_with_no_identity(client, auth_headers, engine, tmp_path) -> None:
    settings = client._transport.app.state.settings
    path = tmp_path / "backups" / "erasures.jsonl"
    settings.backup.erasure_file = str(path)
    try:
        uid = await _add_user(engine, "ledger-one@example.test")
        assert (await client.delete(f"/api/users/{uid}", headers=auth_headers)).status_code == 204
    finally:
        settings.backup.erasure_file = ""

    async with engine.connect() as conn:
        row = (await conn.execute(text(
            "SELECT * FROM erasure_ledger WHERE subject_id = :u"), {"u": uid})).mappings().one()
    assert set(row) == {"id", "subject_id", "erased_at", "actor_pseudonym"}
    stored = " ".join(str(v) for v in row.values())
    assert "@" not in stored and "Ledger" not in stored and "ledger question" not in stored

    line = json.loads(path.read_text().splitlines()[-1])
    assert set(line) == {"subject_id", "erased_at", "actor"} and line["subject_id"] == str(uid)
    assert "@" not in path.read_text()


async def test_reapply_erases_a_resurrected_user_from_table_or_file(engine, setup_test_data, tmp_path) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    settings = Settings()

    # In the table: as if this database were restored from a dump that had the
    # ledger row but in which the user had come back.
    in_table = await _add_user(engine, "ledger-two@example.test")
    async with engine.begin() as conn:
        await conn.execute(text("INSERT INTO erasure_ledger (subject_id, actor_pseudonym) VALUES (:u, 'x')"), {"u": in_table})
    # Only in the file: the dump predates the ledger row.
    in_file = await _add_user(engine, "ledger-three@example.test")
    path = tmp_path / "erasures.jsonl"
    path.write_text(json.dumps({"subject_id": str(in_file), "erased_at": "2026-01-01T00:00:00+00:00", "actor": "x"})
                    + "\nnot json at all\n")

    result = await erasure_ledger.reapply(factory, settings, from_file=path)
    assert result.ok and len(result.erased) == 2 and result.known >= 2

    async with engine.connect() as conn:
        left = (await conn.execute(text("SELECT count(*) FROM users WHERE id = ANY(:ids)"),
                                   {"ids": [in_table, in_file]})).scalar_one()
        chats = (await conn.execute(text("SELECT count(*) FROM conversations WHERE title = 'ledger chat'"))).scalar_one()
    assert left == 0 and chats == 0

    again = await erasure_ledger.reapply(factory, settings, from_file=path)   # nothing left to do
    assert again.ok and again.erased == []


async def test_old_ledger_rows_are_pruned(db) -> None:
    await db.execute(text("INSERT INTO erasure_ledger (subject_id, erased_at) VALUES (gen_random_uuid(), now() - interval '300 days')"))
    await db.execute(text("INSERT INTO erasure_ledger (subject_id, erased_at) VALUES (gen_random_uuid(), now() - interval '10 days')"))
    before = (await db.execute(text("SELECT count(*) FROM erasure_ledger"))).scalar_one()
    assert await erasure_ledger.prune(db, Settings()) == 1
    assert (await db.execute(text("SELECT count(*) FROM erasure_ledger"))).scalar_one() == before - 1


def test_manifest_comparison_rules() -> None:
    from scripts.restore_drill import compare

    manifest = {"data_sources": 3, "users": 10, "wiki_embeddings": 100}
    assert compare(manifest, {"data_sources": 3, "users": 9, "wiki_embeddings": 100}) == []      # erasure shrank users
    assert compare(manifest, {"data_sources": 2, "users": 10, "wiki_embeddings": 100})           # a source went missing
    assert compare(manifest, {"data_sources": 3, "users": 11, "wiki_embeddings": 100})           # more users than backed up


# --- the real thing: dump, erase, restore, drill --------------------------------------

DRILL_DB = "nexus_drill_test"


def _pg(tool: str, *args: str, database: str | None = None) -> subprocess.CompletedProcess:
    url = make_url(DB_URL)
    cmd = [tool, "--host", url.host or "localhost", "--port", str(url.port or 5432), "--username", url.username]
    if database:
        cmd += ["--dbname", database]
    return subprocess.run(cmd + list(args), capture_output=True, text=True,
                          env={**os.environ, "PGPASSWORD": url.password or ""})


@pytest.fixture
def drill_database():
    """A second, throwaway database to restore into.

    Created here when the test role may create databases (as in CI). Otherwise
    set TEST_DRILL_DATABASE_URL to an existing empty database named *_test.
    """
    if not all(shutil.which(t) for t in ("pg_dump", "pg_restore", "createdb", "dropdb")):
        pytest.skip("PostgreSQL client tools are not installed")
    provided = os.environ.get("TEST_DRILL_DATABASE_URL", "")
    if provided:
        assert (make_url(provided).database or "").endswith("_test"), "the drill database must be named *_test"
        yield provided
        return
    _pg("dropdb", "--if-exists", DRILL_DB)
    made = _pg("createdb", DRILL_DB)
    if made.returncode != 0:
        pytest.skip("cannot create a scratch database; set TEST_DRILL_DATABASE_URL to one named *_test")
    yield str(make_url(DB_URL).set(database=DRILL_DB).render_as_string(hide_password=False))
    _pg("dropdb", "--if-exists", DRILL_DB)


async def test_restoring_an_old_backup_does_not_bring_an_erased_user_back(
    client, auth_headers, engine, drill_database, tmp_path, capsys,
) -> None:
    from scripts import restore_drill

    settings = client._transport.app.state.settings
    ledger = tmp_path / "erasures.jsonl"
    uid = await _add_user(engine, "ledger-restore@example.test")
    # Other tests truncate audit_log without resetting the chain head; start
    # this scenario from a consistent trail, as a real installation has.
    from app import audit_chain
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM audit_log"))
        await conn.execute(text(f"UPDATE audit_chain_head SET seq = 0, entry_hash = '{audit_chain.GENESIS}'"))
    await client.post("/api/keys", headers=auth_headers, json={"name": "an audited action before the backup"})

    # 1. Back up while the user still exists, with a manifest of table sizes.
    dump = tmp_path / "nexus-test.dump"
    taken = _pg("pg_dump", "--format=custom", "--no-owner", "--no-privileges", "--file", str(dump),
                database=make_url(DB_URL).database)
    assert taken.returncode == 0, taken.stderr
    async with engine.connect() as conn:
        rows = {t: (await conn.execute(text(f"SELECT count(*) FROM {t}"))).scalar_one()
                for t in restore_drill.STABLE_TABLES + restore_drill.SHRINKABLE_TABLES}
    manifest = tmp_path / "nexus-test.manifest.json"
    manifest.write_text(json.dumps({"rows": rows}))

    # 2. Erase the user afterwards.
    settings.backup.erasure_file = str(ledger)
    try:
        assert (await client.delete(f"/api/users/{uid}", headers=auth_headers)).status_code == 204
    finally:
        settings.backup.erasure_file = ""

    # 3. Restore the old backup somewhere else and run the procedure.
    args = restore_drill.argparse.Namespace(
        dump=dump, manifest=manifest, erasures=ledger, database_url=drill_database, skip_restore=False,
    )
    import asyncio
    passed = await asyncio.to_thread(restore_drill.drill, args)
    out = capsys.readouterr().out
    assert passed, out
    assert "1 re-applied" in out and "audit chain: intact" in out and "match the backup manifest" in out

    restored = create_async_engine(drill_database)
    try:
        async with restored.connect() as conn:
            assert (await conn.execute(text("SELECT count(*) FROM users WHERE id = :u"), {"u": uid})).scalar_one() == 0
            assert (await conn.execute(text("SELECT count(*) FROM conversations WHERE user_id = :u"), {"u": uid})).scalar_one() == 0
            assert (await conn.execute(text("SELECT count(*) FROM users"))).scalar_one() == rows["users"] - 1
    finally:
        await restored.dispose()


async def test_the_drill_fails_on_a_corrupted_dump(drill_database, tmp_path, capsys) -> None:
    from scripts import restore_drill
    import asyncio

    dump = tmp_path / "broken.dump"
    dump.write_bytes(b"PGDMP this is not a real dump" + os.urandom(256))
    args = restore_drill.argparse.Namespace(
        dump=dump, manifest=None, erasures=None, database_url=drill_database, skip_restore=False,
    )
    assert await asyncio.to_thread(restore_drill.drill, args) is False
    assert "[FAIL] restore" in capsys.readouterr().out
