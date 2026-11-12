"""The compliance report and its checks against the strict profile (C15)."""

from __future__ import annotations

import hashlib
import json
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from app import compliance
from app.config import Settings

MEMBER_KEY = "dk_report_member_key_0123456789"
STEWARD = "dana.steward@acme.test"
SOURCE_SECRET = "wiki-token-REPORT-SECRET-91f3"
ENV = {"PRIVACY_PEPPER": "p" * 40, "SESSION_SECRET": "s" * 40}


def _by_id(checks: list[dict]) -> dict[str, dict]:
    return {c["id"]: c for c in checks}


def test_default_configuration_fails_the_expected_checks() -> None:
    checks = _by_id(compliance.evaluate(Settings(), environ={}))
    failing = {cid for cid, c in checks.items() if c["status"] == "FAIL"}
    assert failing == {
        "access.scope_by_project", "auth.api_key_max_age_days", "app.conversation_retention_days",
        "app.query_log_retention_days", "evals.store_text", "evals.retention_days",
        "guardrails.retention_days", "cost_caps.usage_retention_days",
        "privacy.pseudonymize_admin_views", "app.update_check_enabled",
        "governance.require_source_approval", "compliance.require_policy_acceptance",
        "env.PRIVACY_PEPPER", "env.SESSION_SECRET",
    }
    # Already as strict asks, out of the box.
    for passing in ("privacy.show_top_queries_to_all", "graph.enabled", "guardrails.prompt_injection",
                    "guardrails.evidence_injection", "search.answer_cache.enabled", "auth.method"):
        assert checks[passing]["status"] == "PASS", passing
    # No single sign-on: session limits do not apply. Nothing hosted: no allow-list needed.
    assert checks["auth.session_idle_minutes"]["status"] == "N/A"
    assert checks["compliance.allowed_providers"]["status"] == "N/A"
    assert compliance.strict_ready(list(checks.values())) is False
    every = checks["app.query_log_retention_days"]
    assert every["current"] == 90 and "30" in str(every["recommended"]) and every["reason"]


def test_strict_values_pass_every_check() -> None:
    settings = Settings()
    for rule in compliance.STRICT_RULES:
        section, _, field = rule.key.rpartition(".")
        setattr(compliance.setting(settings, section), field, rule.strict)
    checks = compliance.evaluate(settings, environ=ENV)
    assert {c["status"] for c in checks} <= {"PASS", "N/A"}, [c for c in checks if c["status"] == "FAIL"]
    assert compliance.strict_ready(checks)


def test_zero_means_keep_for_ever_and_fails() -> None:
    settings = Settings()
    settings.app.query_log_retention_days = 0
    assert _by_id(compliance.evaluate(settings, environ=ENV))["app.query_log_retention_days"]["status"] == "FAIL"
    settings.app.query_log_retention_days = 14
    assert _by_id(compliance.evaluate(settings, environ=ENV))["app.query_log_retention_days"]["status"] == "PASS"


def test_hosted_provider_needs_an_allow_list() -> None:
    settings = Settings()
    settings.providers.synthesize.provider = "openai"
    settings.providers.synthesize.model = "gpt-test"
    check = _by_id(compliance.evaluate(settings, environ=ENV))["compliance.allowed_providers"]
    assert check["status"] == "FAIL" and "synthesize" in check["reason"]
    settings.compliance.allowed_providers = ["openai"]
    assert _by_id(compliance.evaluate(settings, environ=ENV))["compliance.allowed_providers"]["status"] == "PASS"


def test_session_limits_apply_once_single_sign_on_is_configured() -> None:
    settings = Settings()
    settings.auth.oidc_issuer, settings.auth.oidc_client_id = "https://idp.acme.test", "nexus"
    settings.auth.session_idle_minutes = 240
    checks = _by_id(compliance.evaluate(settings, environ=ENV))
    assert checks["auth.session_idle_minutes"]["status"] == "FAIL"
    assert checks["auth.session_max_hours"]["status"] == "PASS"


@pytest_asyncio.fixture(loop_scope="session")
async def populated(engine, setup_test_data):
    """A member with a key, and a source with a steward, a purpose and a credential."""
    member, source = uuid.uuid4(), uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(text("INSERT INTO users (id, email, name, role) VALUES (:id, 'rita.member@acme.test', 'Rita Member', 'member')"), {"id": member})
        await conn.execute(text("INSERT INTO api_keys (id, user_id, key_hash) VALUES (:id, :u, :h)"),
                           {"id": uuid.uuid4(), "u": member, "h": hashlib.sha256(MEMBER_KEY.encode()).hexdigest()})
        await conn.execute(text("INSERT INTO api_keys (id, user_id, key_hash, expires_at) VALUES (:id, :u, :h, now() - interval '1 day')"),
                           {"id": uuid.uuid4(), "u": member, "h": hashlib.sha256(b"expired-report-key").hexdigest()})
        await conn.execute(
            text("INSERT INTO data_sources (id, name, type, config, classification, steward_email, purpose, approved_at) "
                 "VALUES (:id, 'Handbook', 'wiki', CAST(:c AS jsonb), 'confidential', :st, :p, now())"),
            {"id": source, "c": json.dumps({"base_url": "https://wiki.acme.test", "api_token": SOURCE_SECRET}),
             "st": STEWARD, "p": f"Support answers; ask {STEWARD} before widening"},
        )
    yield {"member": member, "source": source}
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM data_sources WHERE id = :s"), {"s": source})
        await conn.execute(text("DELETE FROM audit_log WHERE user_id = :u"), {"u": member})
        await conn.execute(text("DELETE FROM api_keys WHERE user_id = :u"), {"u": member})
        await conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": member})


async def test_report_is_for_administrators(client, auth_headers, populated) -> None:
    assert (await client.get("/api/admin/compliance/report")).status_code == 401
    member = await client.get("/api/admin/compliance/report", headers={"DK-API-Key": MEMBER_KEY})
    assert member.status_code == 403
    assert (await client.get("/api/admin/compliance/report?format=pdf", headers=auth_headers)).status_code == 422


async def test_report_covers_the_installation(client, auth_headers, populated) -> None:
    resp = await client.get("/api/admin/compliance/report", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    report = resp.json()
    for section in ("generated_at", "version", "commit", "profile", "strict_ready", "checks", "authentication",
                    "access", "providers", "outbound", "sources", "retention_days", "evaluation", "guardrails",
                    "privacy", "policy", "users_by_role", "api_keys", "audit", "backup", "decisions_for_people"):
        assert section in report, section
    assert report["profile"] == "standard" and isinstance(report["strict_ready"], bool)
    assert {c["status"] for c in report["checks"]} <= {"PASS", "FAIL", "N/A"}
    assert all({"key", "current", "recommended", "reason"} <= set(c) for c in report["checks"])
    assert [c["capability"] for c in report["providers"]["capabilities"]] == ["embed", "distill", "rerank", "synthesize"]

    handbook = next(s for s in report["sources"] if s["name"] == "Handbook")
    assert handbook["classification"] == "confidential" and handbook["steward_assigned"] is True
    assert handbook["approved"] is True and "last_reconcile_at" in handbook and handbook["document_count"] == 0
    assert report["users_by_role"]["member"] >= 1 and report["users_by_role"]["admin"] >= 1
    assert report["api_keys"]["expired"] >= 1 and report["api_keys"]["active"] >= 2
    assert report["policy"]["users_total"] >= 2
    assert report["audit"]["chain_intact"] in (True, False) and report["audit"]["sink"] == "none"
    assert set(report["retention_days"]) >= {"query_log", "audit_log", "conversations", "evaluations",
                                             "guardrail_events", "token_usage", "erasure_ledger"}


async def test_report_carries_no_secret_and_no_address(client, auth_headers, populated, setup_test_data) -> None:
    as_json = (await client.get("/api/admin/compliance/report", headers=auth_headers)).text
    markdown = await client.get("/api/admin/compliance/report?format=md", headers=auth_headers)
    assert markdown.status_code == 200 and markdown.headers["content-type"].startswith("text/markdown")
    assert "attachment" in markdown.headers["content-disposition"]
    for body in (as_json, markdown.text):
        for forbidden in (SOURCE_SECRET, STEWARD, "rita.member@acme.test", "Rita Member", MEMBER_KEY,
                          setup_test_data["api_key"], hashlib.sha256(MEMBER_KEY.encode()).hexdigest()):
            assert forbidden not in body
        assert not compliance._EMAIL.search(body), compliance._EMAIL.search(body)
        assert "[address removed]" in body  # the purpose named a person; the report does not


async def test_markdown_has_stable_headings(client, auth_headers, populated) -> None:
    text_ = (await client.get("/api/admin/compliance/report?format=md", headers=auth_headers)).text
    headings = [line for line in text_.splitlines() if line.startswith("#")]
    assert headings == [
        "# Nexus compliance report",
        "## 1. Checks against the strict profile",
        "## 2. Sign-in and access",
        "## 3. Model providers and data leaving the installation",
        "## 4. Sources",
        "## 5. Retention",
        "## 6. Quality evaluation and guardrails",
        "## 7. Privacy and transparency",
        "## 8. Accounts",
        "## 9. Audit trail and backups",
        "## 10. Decisions only people can make",
    ]
    assert "| Handbook | wiki | confidential | assigned | yes |" in text_


async def test_script_prints_the_same_report(engine, populated, monkeypatch, capsys) -> None:
    from scripts import compliance_report
    from tests.conftest import DB_URL

    report = await compliance_report.run(DB_URL)
    assert "checks" in report and any(s["name"] == "Handbook" for s in report["sources"])
    assert SOURCE_SECRET not in compliance.render_markdown(report)


# ------------------------------------------------------------ strict profile (C17)

def test_strict_profile_fills_only_what_was_not_set() -> None:
    settings = Settings(compliance={"profile": "strict"}, app={"query_log_retention_days": 60})
    assert settings.access.scope_by_project is True
    assert settings.app.conversation_retention_days == 90 and settings.app.update_check_enabled is False
    assert settings.evals.store_text is False and settings.evals.retention_days == 30
    assert settings.privacy.pseudonymize_admin_views is True and settings.auth.api_key_max_age_days == 180
    assert settings.governance.require_source_approval is True and settings.compliance.require_policy_acceptance is True
    assert settings.search.answer_cache.enabled is True and settings.graph.enabled is False
    # What config.yaml says wins, and the report can tell the two apart.
    assert settings.app.query_log_retention_days == 60
    assert "app.query_log_retention_days" not in settings.compliance.from_profile
    assert "access.scope_by_project" in settings.compliance.from_profile

    checks = _by_id(compliance.evaluate(settings, environ=ENV))
    assert checks["app.query_log_retention_days"]["status"] == "FAIL"
    assert checks["access.scope_by_project"]["from_profile"] is True
    assert [c for c in checks.values() if c["status"] == "FAIL"] == [checks["app.query_log_retention_days"]]


def test_standard_profile_changes_nothing() -> None:
    plain, standard = Settings(), Settings(compliance={"profile": "standard"})
    assert standard.model_dump() == plain.model_dump() and standard.compliance.from_profile == []
    with pytest.raises(Exception):
        Settings(compliance={"profile": "paranoid"})


def test_strict_profile_alone_is_strict_ready() -> None:
    checks = compliance.evaluate(Settings(compliance={"profile": "strict"}), environ=ENV)
    assert {c["status"] for c in checks} <= {"PASS", "N/A"} and compliance.strict_ready(checks)


def test_strict_refuses_to_start_half_configured() -> None:
    strict = Settings(compliance={"profile": "strict"})
    with pytest.raises(RuntimeError) as refusal:
        compliance.check_startup(strict, environ={})
    assert "PRIVACY_PEPPER" in str(refusal.value) and "SESSION_SECRET" in str(refusal.value)
    assert compliance.check_startup(strict, environ=ENV) == []

    nobody = Settings(compliance={"profile": "strict"}, auth={"allow_api_keys": False})
    with pytest.raises(RuntimeError, match="Nobody could sign in"):
        compliance.check_startup(nobody, environ=ENV)

    hosted = Settings(compliance={"profile": "strict"}, providers={"synthesize": {"provider": "openai", "model": "m"}})
    warnings = compliance.check_startup(hosted, environ=ENV)
    assert len(warnings) == 1 and "allowed_providers" in warnings[0]

    # The standard profile never refuses.
    assert compliance.check_startup(Settings(), environ={}) == []


def test_compliance_example_config_is_strict_ready(monkeypatch) -> None:
    from pathlib import Path

    from app.config import load_settings

    root = Path(__file__).resolve().parents[2]
    monkeypatch.setenv("DK_CONFIG_PATH", str(root / "config.compliance.example.yaml"))
    settings = load_settings()
    assert settings.compliance.profile == "strict" and len(settings.compliance.from_profile) == len(compliance.STRICT_RULES)
    checks = compliance.evaluate(settings, environ=ENV)
    assert {c["status"] for c in checks} <= {"PASS", "N/A"}, [c for c in checks if c["status"] == "FAIL"]
    # The other examples stay on the standard profile.
    monkeypatch.setenv("DK_CONFIG_PATH", str(root / "config.prod.example.yaml"))
    assert load_settings().compliance.profile == "standard"
