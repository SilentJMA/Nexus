"""Transparency and policy acceptance (C06)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.policy import policy_version, resolve_acceptable_use


def test_version_changes_with_text_or_link() -> None:
    base = policy_version("Be careful.", "https://intranet/privacy")
    assert len(base) == 16 and int(base, 16) >= 0
    assert policy_version("Be careful.", "https://intranet/privacy") == base
    assert policy_version("Be very careful.", "https://intranet/privacy") != base
    assert policy_version("Be careful.", "https://intranet/privacy-v2") != base


def test_inline_text_is_used_as_is(tmp_path: Path) -> None:
    assert resolve_acceptable_use("# Rules\nBe careful.", tmp_path) == "# Rules\nBe careful."
    assert resolve_acceptable_use("", tmp_path) == ""


def test_a_file_next_to_the_config_is_read(tmp_path: Path) -> None:
    (tmp_path / "aup.md").write_text("From a file.\n")
    assert resolve_acceptable_use("aup.md", tmp_path) == "From a file."


def test_a_path_outside_the_config_directory_is_refused(tmp_path: Path) -> None:
    outside = tmp_path / "secret.txt"
    outside.write_text("do not read")
    inside = tmp_path / "conf"
    inside.mkdir()
    assert resolve_acceptable_use("../secret.txt", inside) == ""
    assert resolve_acceptable_use(str(outside), inside) == ""


def test_the_shipped_template_says_it_is_a_template() -> None:
    text = (Path(__file__).resolve().parents[2] / "docs" / "legal" / "acceptable-use.en.md").read_text()
    assert "template" in text.lower()


# --- API -------------------------------------------------------------------


@pytest.fixture
def policy_settings(client):
    settings = client._transport.app.state.settings
    before = (settings.app.acceptable_use, settings.app.privacy_notice_url,
              settings.compliance.require_policy_acceptance)
    settings.app.acceptable_use = "Check the source before you act."
    settings.app.privacy_notice_url = "https://intranet.example/privacy"
    yield settings
    (settings.app.acceptable_use, settings.app.privacy_notice_url,
     settings.compliance.require_policy_acceptance) = before


async def test_flag_off_asks_for_nothing(client, auth_headers, policy_settings) -> None:
    body = (await client.get("/api/policy", headers=auth_headers)).json()
    assert body["required"] is False
    assert body["acceptable_use"] == "Check the source before you act."
    resp = await client.post("/api/query", headers=auth_headers, json={"query": "hello", "project_ids": []})
    assert resp.status_code != 428


async def test_flag_on_blocks_until_accepted_and_reprompts_on_change(
    client, auth_headers, policy_settings, engine,
) -> None:
    from sqlalchemy import text

    policy_settings.compliance.require_policy_acceptance = True
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM policy_acceptances"))

    blocked = await client.post("/api/query", headers=auth_headers, json={"query": "hello", "project_ids": []})
    assert blocked.status_code == 428
    assert blocked.json()["detail"]["code"] == "policy_acceptance_required"

    stale = await client.post("/api/me/policy-acceptance", headers=auth_headers,
                              json={"policy_version": "0000000000000000"})
    assert stale.status_code == 409

    accepted = await client.post("/api/me/policy-acceptance", headers=auth_headers)
    assert accepted.status_code == 200 and accepted.json()["accepted"] is True
    assert (await client.get("/api/policy", headers=auth_headers)).json()["accepted"] is True
    ok = await client.post("/api/query", headers=auth_headers, json={"query": "hello", "project_ids": []})
    assert ok.status_code != 428

    report = (await client.get("/api/admin/policy-acceptances", headers=auth_headers)).json()
    assert report["accepted_users"] >= 1 and report["percent_accepted"] > 0

    async with engine.connect() as conn:
        audited = (await conn.execute(text(
            "SELECT count(*) FROM audit_log WHERE action = 'policy_accepted'"))).scalar_one()
    assert audited == 1

    # Editing the text is a new version: acceptance no longer counts.
    policy_settings.app.acceptable_use = "Check the source. Twice."
    again = await client.post("/api/query", headers=auth_headers, json={"query": "hello", "project_ids": []})
    assert again.status_code == 428


async def test_acceptances_go_with_the_user(db) -> None:
    import uuid

    from sqlalchemy import text

    from app.models.schema import User, UserRole
    from app.repositories.policy import PolicyRepository
    from app.repositories.users import UsersRepository

    admin = User(email="a@example.com", name="a", role=UserRole.admin)
    member = User(email="m@example.com", name="m", role=UserRole.member)
    db.add_all([admin, member])
    await db.flush()
    assert await PolicyRepository(db).accept(member.id, "abc") is True
    assert await PolicyRepository(db).accept(member.id, "abc") is False
    await UsersRepository(db).erase(member.id, acting_user_id=uuid.uuid4())
    assert (await db.execute(text("SELECT count(*) FROM policy_acceptances"))).scalar_one() == 0
