"""The compliance report: what this installation is configured to do, and how
that compares with the strict profile.

``STRICT_RULES`` is the one statement of what "strict" means. The checks here
evaluate the running configuration against it; the ``strict`` profile
(``compliance.profile``) uses the same table to supply defaults.

The report is written to be pasted into a record of processing: it carries
counts and settings, never a secret, an e-mail address or a source credential.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

PASS, FAIL, NOT_APPLICABLE = "PASS", "FAIL", "N/A"

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


@dataclass(frozen=True)
class Rule:
    key: str          # dotted path into the settings
    strict: Any       # the strict profile's value
    kind: str         # equals | at_most (a positive number no larger than this) | one_of
    reason: str       # one line: why the strict value matters
    link: str         # where an administrator changes it ("" = config.yaml only)
    accept: tuple = ()  # for one_of: every acceptable value


STRICT_RULES: tuple[Rule, ...] = (
    Rule("access.scope_by_project", True, "equals",
         "People read only the projects they are members of.", ""),
    Rule("auth.session_idle_minutes", 30, "at_most",
         "A browser left unattended is signed out.", ""),
    Rule("auth.session_max_hours", 12, "at_most",
         "A session ends within a working day whatever the activity.", ""),
    Rule("auth.api_key_max_age_days", 180, "at_most",
         "API keys expire instead of living for ever.", ""),
    Rule("app.conversation_retention_days", 90, "at_most",
         "Conversations are deleted after a set time, not kept indefinitely.", ""),
    Rule("app.query_log_retention_days", 30, "at_most",
         "The log of who asked what is kept only as long as it is useful.", ""),
    Rule("evals.store_text", False, "equals",
         "Quality review keeps scores, not the text of questions and answers.", "/settings"),
    Rule("evals.retention_days", 30, "at_most",
         "Evaluation records are short-lived.", ""),
    Rule("guardrails.retention_days", 30, "at_most",
         "Guardrail findings are short-lived.", ""),
    Rule("cost_caps.usage_retention_days", 30, "at_most",
         "Per-user usage rows are short-lived; totals are computed on read.", ""),
    Rule("privacy.pseudonymize_admin_views", True, "equals",
         "Administrator views show pseudonyms instead of names.", ""),
    Rule("privacy.show_top_queries_to_all", False, "equals",
         "Other people's questions are not shown to everyone.", ""),
    Rule("app.update_check_enabled", False, "equals",
         "No outbound request is made to look for a newer version.", ""),
    Rule("governance.require_source_approval", True, "equals",
         "A new source is not indexed until an administrator approves it.", "/sources"),
    Rule("compliance.require_policy_acceptance", True, "equals",
         "People accept the acceptable-use policy before asking.", ""),
    Rule("graph.enabled", False, "equals",
         "No derived profile of people and things is built from the content.", ""),
    Rule("memory.enabled", False, "equals",
         "Nexus does not remember anything about a person between conversations.", "/settings"),
    Rule("ingestion.describe_tables", False, "equals",
         "Document tables are not sent to a model to be described at indexing time.", "/settings"),
    Rule("guardrails.prompt_injection", "block", "equals",
         "Attempts to override the assistant's instructions are refused.", "/settings"),
    Rule("guardrails.evidence_injection", "flag", "one_of",
         "Instructions planted in documents are recorded (or removed).", "/settings", ("flag", "drop", "block")),
    Rule("search.answer_cache.enabled", True, "equals",
         "Repeated questions are answered from the cache: less content is sent to the model again.", "/settings"),
)

# Decisions the software cannot make. Listed in the report so they are not forgotten.
HUMAN_DECISIONS: tuple[str, ...] = (
    "Data protection impact assessment completed and signed",
    "Legal basis for processing employee-generated content and logs",
    "Works agreement, where counsel and the works council require one",
    "Processor contracts and transfer assessment for any hosting or hosted-model provider",
    "Copyright holder named in LICENSE; third-party licence review (see docs/licenses/README.md)",
    "API terms reviewed for every connected service",
    "Independent penetration test of the deployed system",
    "Privacy notice and acceptable-use text approved; users briefed",
    "Classification and steward approval for every source",
    "Incident-response procedure and breach-notification owner",
    "Records of processing registered",
    "Hosting hardening: disk and database encryption, backup location and access, egress allow-list",
    "Quarterly restore drill performed and signed",
)


# ------------------------------------------------------------------ checks

def setting(settings: Any, key: str) -> Any:
    value = settings
    for part in key.split("."):
        value = getattr(value, part)
    return value


def _judge(rule: Rule, value: Any) -> str:
    if rule.kind == "equals":
        return PASS if value == rule.strict else FAIL
    if rule.kind == "at_most":
        return PASS if isinstance(value, (int, float)) and 0 < value <= rule.strict else FAIL
    if rule.kind == "one_of":
        return PASS if value in rule.accept else FAIL
    raise ValueError(rule.kind)


def _recommended(rule: Rule) -> Any:
    if rule.kind == "at_most":
        return f"{rule.strict} or less (not 0)"
    if rule.kind == "one_of":
        return " or ".join(str(v) for v in rule.accept)
    return rule.strict


def _sso_configured(settings: Any) -> bool:
    auth = settings.auth
    return bool(auth.oidc_issuer and auth.oidc_client_id)


def _capabilities(settings: Any) -> list[dict[str, Any]]:
    from app.providers import policy as provider_policy

    rows = []
    for name in ("embed", "distill", "rerank", "synthesize"):
        cfg = getattr(settings.providers, name)
        if not cfg.provider:
            rows.append({"capability": name, "provider": None, "model": None, "locality": None,
                         "endpoint_host": None, "allowed_by_policy": None})
            continue
        host = urlsplit(cfg.base_url).hostname if cfg.base_url else None
        rows.append({
            "capability": name,
            "provider": cfg.provider,
            "model": cfg.model or None,
            "locality": provider_policy.provider_locality(cfg.provider, cfg.base_url),
            "endpoint_host": host,
            "allowed_by_policy": provider_policy.problem(cfg.provider, cfg.base_url) is None,
        })
    return rows


def evaluate(settings: Any, environ: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Every strict-profile rule against the current configuration."""
    environ = os.environ if environ is None else environ
    from_profile = set(getattr(settings.compliance, "from_profile", []) or [])
    sso = _sso_configured(settings)
    checks: list[dict[str, Any]] = []

    for rule in STRICT_RULES:
        value = setting(settings, rule.key)
        status = _judge(rule, value)
        note = ""
        if rule.key.startswith("auth.session_") and not sso:
            status, note = NOT_APPLICABLE, "Single sign-on is not configured, so there are no browser sessions."
        if rule.key == "auth.api_key_max_age_days" and not settings.auth.allow_api_keys:
            status, note = NOT_APPLICABLE, "API keys are turned off."
        checks.append({
            "id": rule.key, "key": rule.key, "status": status, "current": value,
            "recommended": _recommended(rule), "reason": note or rule.reason, "link": rule.link,
            "from_profile": rule.key in from_profile,
        })

    def extra(id_: str, key: str, status: str, current: Any, recommended: Any, reason: str) -> None:
        checks.append({"id": id_, "key": key, "status": status, "current": current,
                       "recommended": recommended, "reason": reason, "link": "", "from_profile": False})

    signs_in = sso or bool(settings.auth.allow_api_keys)
    extra("auth.method", "auth.oidc_* / auth.allow_api_keys", PASS if signs_in else FAIL,
          "single sign-on" if sso else ("API keys" if settings.auth.allow_api_keys else "none"),
          "single sign-on", "There has to be a way to sign in; single sign-on ties accounts to the identity provider.")

    for variable, why in (
        ("PRIVACY_PEPPER", "Pseudonyms cannot be computed without it."),
        ("SESSION_SECRET", "Sign-in state and session cookies are signed with it."),
    ):
        present = bool((environ.get(variable) or "").strip())
        extra(f"env.{variable}", f"{variable} (.env)", PASS if present else FAIL,
              "set" if present else "not set", "set", why)

    hosted = [c["capability"] for c in _capabilities(settings) if c["locality"] == "hosted"]
    allowed = list(settings.compliance.allowed_providers or [])
    if not hosted:
        extra("compliance.allowed_providers", "compliance.allowed_providers", NOT_APPLICABLE,
              allowed, "the providers you have approved",
              "No capability uses a hosted provider, so nothing leaves this network for a model.")
    else:
        extra("compliance.allowed_providers", "compliance.allowed_providers", PASS if allowed else FAIL,
              allowed, "the providers you have approved",
              f"Content is sent to a hosted provider for: {', '.join(hosted)}. Name the providers that are permitted.")
    return checks


def strict_ready(checks: list[dict[str, Any]]) -> bool:
    return not any(c["status"] == FAIL for c in checks)


def check_startup(settings: Any, environ: dict[str, str] | None = None) -> list[str]:
    """Under the strict profile, refuse to start half-configured.

    Raises ``RuntimeError`` for what must be fixed; returns warnings for what
    should be looked at. Does nothing under the standard profile.
    """
    if getattr(settings.compliance, "profile", "standard") != "strict":
        return []
    environ = os.environ if environ is None else environ
    errors: list[str] = []
    for variable, why in (
        ("PRIVACY_PEPPER", "pseudonyms in administrator views are computed with it"),
        ("SESSION_SECRET", "sign-in state and session cookies are signed with it"),
    ):
        if not (environ.get(variable) or "").strip():
            errors.append(f"{variable} is not set ({why}). Add a long random value to .env; ./setup.sh generates one.")
    if not _sso_configured(settings) and not settings.auth.allow_api_keys:
        errors.append(
            "Nobody could sign in: single sign-on is not configured (auth.oidc_issuer, auth.oidc_client_id) "
            "and auth.allow_api_keys is off. Configure single sign-on or allow API keys."
        )
    if errors:
        raise RuntimeError("compliance.profile is strict, and:\n  - " + "\n  - ".join(errors))

    warnings: list[str] = []
    hosted = [c["capability"] for c in _capabilities(settings) if c["locality"] == "hosted"]
    if hosted and not settings.compliance.allowed_providers:
        warnings.append(
            f"Content is sent to a hosted model provider for {', '.join(hosted)}, and compliance.allowed_providers "
            "is empty. Name the providers this installation may use."
        )
    return warnings


# ------------------------------------------------------------------ report

def _scrub(value: str | None) -> str | None:
    """Free text an administrator typed may contain an address; the report must not."""
    return _EMAIL.sub("[address removed]", value) if value else value


def _commit() -> str:
    for variable in ("NEXUS_COMMIT", "GIT_COMMIT", "SOURCE_COMMIT"):
        if os.environ.get(variable):
            return os.environ[variable][:12]
    try:
        root = Path(__file__).resolve().parents[2]
        head = (root / ".git" / "HEAD").read_text().strip()
        if head.startswith("ref: "):
            return (root / ".git" / head[5:]).read_text().strip()[:12]
        return head[:12]
    except OSError:
        return "unknown"


def _last_backup(settings: Any) -> dict[str, Any]:
    candidates = [Path(os.environ.get("BACKUP_DIR", "/backups"))]
    if settings.backup.erasure_file:
        candidates.insert(0, Path(settings.backup.erasure_file).parent)
    for folder in candidates:
        try:
            dumps = sorted(folder.glob("nexus-*.dump*"), key=lambda p: p.stat().st_mtime)
        except OSError:
            continue
        if folder.is_dir():
            newest = dumps[-1] if dumps else None
            return {
                "volume_mounted": True,
                "backups_found": len(dumps),
                "last_backup_at": datetime.fromtimestamp(newest.stat().st_mtime, tz=timezone.utc).isoformat() if newest else None,
            }
    return {"volume_mounted": False, "backups_found": 0, "last_backup_at": None}


async def build_report(db: AsyncSession, settings: Any) -> dict[str, Any]:
    from app import audit_chain, audit_sink
    from app.models.schema import ApiKey, User
    from app.policy import current_policy
    from app.providers import policy as provider_policy
    from app.repositories.policy import PolicyRepository
    from app.repositories.sources import SourcesRepository

    try:
        from app.api.routes import NEXUS_VERSION as version
    except Exception:  # the script may run where the API cannot be imported
        version = "unknown"

    now = datetime.now(timezone.utc)
    sso = _sso_configured(settings)
    checks = evaluate(settings)

    roles = dict((await db.execute(select(User.role, func.count()).group_by(User.role))).all())
    keys_total = int((await db.execute(select(func.count()).select_from(ApiKey))).scalar_one())
    keys_expired = int((await db.execute(
        select(func.count()).select_from(ApiKey).where(ApiKey.expires_at.isnot(None), ApiKey.expires_at < now)
    )).scalar_one())

    policy = current_policy(settings)
    accepted, total_users = await PolicyRepository(db).counts(policy.version)

    sources = []
    for details in await SourcesRepository(db).list_with_details():
        s = details.source
        sources.append({
            "name": _scrub(s.name),
            "type": s.type.value,
            "classification": s.classification or "internal",
            "steward_assigned": bool(s.steward_email),
            "purpose": _scrub(s.purpose),
            "approved": s.approved_at is not None,
            "last_sync_at": s.last_sync_at.isoformat() if s.last_sync_at else None,
            "last_reconcile_at": s.last_reconcile_at.isoformat() if s.last_reconcile_at else None,
            "last_reconcile_removed": s.last_reconcile_deleted,
            "reconcile_warning": bool(s.reconcile_warning),
            "document_count": details.document_count,
        })

    chain = await audit_chain.verify(db)
    sink = audit_sink.current()
    app, auth = settings.app, settings.auth

    return {
        "generated_at": now.isoformat(),
        "version": version,
        "commit": _commit(),
        "profile": getattr(settings.compliance, "profile", "standard"),
        "strict_ready": strict_ready(checks),
        "checks": checks,
        "authentication": {
            "single_sign_on": sso,
            "identity_provider": (auth.oidc_provider_label or auth.oidc_provider or None) if sso else None,
            "api_keys_allowed": bool(auth.allow_api_keys),
            "session_idle_minutes": auth.session_idle_minutes,
            "session_max_hours": auth.session_max_hours,
            "api_key_max_age_days": auth.api_key_max_age_days,
            "failed_sign_in_limit": auth.failed_auth_limit,
            "failed_sign_in_window_minutes": auth.failed_auth_window_minutes,
        },
        "access": {"scope_by_project": bool(settings.access.scope_by_project)},
        "providers": {
            "capabilities": _capabilities(settings),
            "allowed_providers": provider_policy.allowed_providers(),
            "allowed_base_urls": list(settings.compliance.allowed_base_urls or []),
        },
        "outbound": {
            "update_check_enabled": bool(app.update_check_enabled),
            "interface_telemetry": "disabled in the shipped build",
            "external_fonts_or_scripts": "none; assets are served by this installation",
        },
        "sources": sources,
        "retention_days": {
            "query_log": app.query_log_retention_days,
            "audit_log": app.audit_log_retention_days,
            "conversations": app.conversation_retention_days,
            "evaluations": settings.evals.retention_days,
            "guardrail_events": settings.guardrails.retention_days,
            "token_usage": settings.cost_caps.usage_retention_days,
            "erasure_ledger": settings.backup.ledger_retention_days,
            "invitations_expire_after": auth.invite_expiry_days,
        },
        "evaluation": {
            "enabled": settings.evals.enabled,
            "model_judge": settings.evals.llm_judge,
            "judge_sample_rate": settings.evals.judge_sample_rate,
            "stores_question_and_answer_text": settings.evals.store_text,
        },
        "guardrails": {
            "enabled": settings.guardrails.enabled,
            "prompt_injection": settings.guardrails.prompt_injection,
            "evidence_injection": settings.guardrails.evidence_injection,
            "redact_secrets": settings.guardrails.redact_secrets,
            "redact_card_numbers": settings.guardrails.redact_card_numbers,
            "redact_emails": settings.guardrails.redact_emails,
            "scan_output": settings.guardrails.scan_output,
            "blocked_terms_configured": len(settings.guardrails.blocked_terms or []),
        },
        "privacy": {
            "pseudonymize_admin_views": bool(settings.privacy.pseudonymize_admin_views),
            "pepper_set": bool((os.environ.get("PRIVACY_PEPPER") or "").strip()),
            "show_top_queries_to_all": bool(settings.privacy.show_top_queries_to_all),
        },
        "policy": {
            "acceptance_required": policy.required,
            "policy_configured": bool(policy.acceptable_use),
            "privacy_notice_linked": bool(policy.privacy_notice_url),
            "version": policy.version,
            "users_accepted": accepted,
            "users_total": total_users,
        },
        "users_by_role": {
            (role.value if hasattr(role, "value") else str(role)): int(count) for role, count in roles.items()
        },
        "api_keys": {"active": keys_total - keys_expired, "expired": keys_expired},
        "audit": {
            "chain_intact": chain.ok,
            "entries_checked": chain.as_dict().get("checked"),
            "sink": sink.kind,
            "sink_events_dropped": sink.dropped,
        },
        "backup": {**_last_backup(settings), "schedule": os.environ.get("BACKUP_SCHEDULE") or None},
        "decisions_for_people": list(HUMAN_DECISIONS),
    }


# ---------------------------------------------------------------- markdown

def _show(value: Any) -> str:
    if value is None or value == "" or value == []:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value)
    return str(value).replace("|", "/").replace("\n", " ")


def _table(header: list[str], rows: list[list[Any]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(_show(cell) for cell in row) + " |" for row in rows]
    return lines


def _pairs(mapping: dict[str, Any]) -> list[str]:
    return _table(["Setting", "Value"], [[k.replace("_", " "), v] for k, v in mapping.items()])


def render_markdown(report: dict[str, Any]) -> str:
    checks = report["checks"]
    failing = [c for c in checks if c["status"] == FAIL]
    out: list[str] = [
        "# Nexus compliance report",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Version: {report['version']} (commit {report['commit']})",
        f"- Compliance profile: {report['profile']}",
        f"- Meets the strict profile: {'yes' if report['strict_ready'] else f'no - {len(failing)} check(s) fail'}",
        "",
        "This report describes configuration and counts. It contains no credentials, no e-mail",
        "addresses and no content of questions or documents.",
        "",
        "## 1. Checks against the strict profile",
        "",
        *_table(["Result", "Setting", "Current", "Recommended", "Why"],
                [[c["status"], f"`{c['key']}`", c["current"], c["recommended"], c["reason"]] for c in checks]),
        "",
        "## 2. Sign-in and access",
        "",
        *_pairs(report["authentication"]),
        "",
        *_pairs({"people read only their own projects": report["access"]["scope_by_project"]}),
        "",
        "## 3. Model providers and data leaving the installation",
        "",
        *_table(["Capability", "Provider", "Model", "Where it runs", "Endpoint host", "Allowed by policy"],
                [[c["capability"], c["provider"] or "not configured", c["model"], c["locality"],
                  c["endpoint_host"], c["allowed_by_policy"]] for c in report["providers"]["capabilities"]]),
        "",
        *_pairs({
            "allowed providers": report["providers"]["allowed_providers"] or "any",
            "allowed endpoints": report["providers"]["allowed_base_urls"] or "any",
            **report["outbound"],
        }),
        "",
        "## 4. Sources",
        "",
    ]
    if report["sources"]:
        out += _table(
            ["Source", "Type", "Classification", "Steward", "Approved", "Purpose", "Last sync",
             "Last deletion check", "Documents"],
            [[s["name"], s["type"], s["classification"], "assigned" if s["steward_assigned"] else "none",
              s["approved"], s["purpose"], s["last_sync_at"], s["last_reconcile_at"], s["document_count"]]
             for s in report["sources"]],
        )
    else:
        out.append("No sources are connected.")
    out += [
        "",
        "## 5. Retention",
        "",
        "Days each kind of record is kept (0 = until deleted by hand).",
        "",
        *_pairs(report["retention_days"]),
        "",
        "## 6. Quality evaluation and guardrails",
        "",
        *_pairs({f"evaluation: {k}": v for k, v in report["evaluation"].items()}),
        "",
        *_pairs({f"guardrails: {k}": v for k, v in report["guardrails"].items()}),
        "",
        "## 7. Privacy and transparency",
        "",
        *_pairs({**report["privacy"], **{f"policy: {k}": v for k, v in report["policy"].items()}}),
        "",
        "## 8. Accounts",
        "",
        *_pairs({**{f"users: {role}": n for role, n in sorted(report["users_by_role"].items())},
                 "API keys: active": report["api_keys"]["active"],
                 "API keys: expired": report["api_keys"]["expired"]}),
        "",
        "## 9. Audit trail and backups",
        "",
        *_pairs({**{f"audit: {k}": v for k, v in report["audit"].items()},
                 **{f"backup: {k}": v for k, v in report["backup"].items()}}),
        "",
        "## 10. Decisions only people can make",
        "",
        "The software cannot confirm these. Each needs a named owner.",
        "",
        *[f"- [ ] {item}" for item in report["decisions_for_people"]],
        "",
    ]
    return "\n".join(out)
