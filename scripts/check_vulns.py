#!/usr/bin/env python3
"""Fail on known vulnerabilities in dependencies, apart from recorded exceptions.

    pip-audit -r backend/requirements.lock --require-hashes --disable-pip -f json -o pip-audit.json || true
    python scripts/check_vulns.py pip pip-audit.json

    (cd frontend && npm audit --omit=dev --json > ../npm-audit.json || true)
    python scripts/check_vulns.py npm npm-audit.json

Python findings carry no severity, so every one counts. npm findings count
from ``high`` upwards. A finding listed in ``docs/security/audit-allowlist.yml``
with a reason and an expiry date is tolerated until that date; after it the
entry fails the check by itself, so nothing stays excepted by default.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWLIST = ROOT / "docs" / "security" / "audit-allowlist.yml"
FAILING_NPM_SEVERITIES = {"high", "critical"}


@dataclass(frozen=True)
class Finding:
    ecosystem: str
    package: str
    version: str
    ids: frozenset[str]      # every identifier the advisory goes by
    severity: str = ""
    fix: str = ""

    @property
    def label(self) -> str:
        return sorted(self.ids, key=lambda i: (not i.startswith("GHSA"), i))[0]


def pip_findings(report: dict) -> list[Finding]:
    found: dict[tuple[str, frozenset[str]], Finding] = {}
    for dep in report.get("dependencies", []):
        for vuln in dep.get("vulns", []):
            ids = frozenset([vuln["id"], *vuln.get("aliases", [])])
            found[(dep["name"], ids)] = Finding(
                "python", dep["name"], dep.get("version", ""), ids, fix=", ".join(vuln.get("fix_versions", [])),
            )
    return sorted(found.values(), key=lambda f: (f.package, f.label))


def npm_findings(report: dict) -> list[Finding]:
    found: dict[tuple[str, str], Finding] = {}
    for package, entry in report.get("vulnerabilities", {}).items():
        for via in entry.get("via", []):
            if not isinstance(via, dict):
                continue  # a package name: that package has its own entry
            severity = str(via.get("severity", "")).lower()
            if severity not in FAILING_NPM_SEVERITIES:
                continue
            match = re.search(r"GHSA-[0-9a-z]{4}-[0-9a-z]{4}-[0-9a-z]{4}", str(via.get("url", "")))
            advisory = match.group(0) if match else str(via.get("source", via.get("title", "unknown")))
            name = via.get("name") or package
            found[(name, advisory)] = Finding("npm", name, str(via.get("range", "")), frozenset([advisory]), severity)
    return sorted(found.values(), key=lambda f: (f.package, f.label))


def load_allowlist(path: Path = ALLOWLIST) -> list[dict]:
    if not path.exists():
        return []
    import yaml

    entries = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("allow") or []
    for entry in entries:
        missing = [k for k in ("id", "package", "ecosystem", "reason", "expires") if not str(entry.get(k) or "").strip()]
        if missing:
            raise SystemExit(f"audit-allowlist.yml: entry {entry.get('id', '?')} is missing {', '.join(missing)}")
        if not isinstance(entry["expires"], dt.date):
            entry["expires"] = dt.date.fromisoformat(str(entry["expires"]))
    return entries


def judge(findings: list[Finding], allowlist: list[dict], today: dt.date) -> tuple[list[str], list[str]]:
    """Returns (problems, notes)."""
    problems, notes = [], []
    for finding in findings:
        entry = next(
            (e for e in allowlist
             if e["ecosystem"] == finding.ecosystem and e["package"] == finding.package and e["id"] in finding.ids),
            None,
        )
        detail = f"{finding.package} {finding.version}: {finding.label}"
        if finding.severity:
            detail += f" ({finding.severity})"
        if finding.fix:
            detail += f" - fixed in {finding.fix}"
        if entry is None:
            problems.append(detail)
        elif entry["expires"] < today:
            problems.append(f"{detail} - its exception expired on {entry['expires']}")
        else:
            notes.append(f"{detail} - excepted until {entry['expires']}")
    return problems, notes


def main() -> int:
    parser = argparse.ArgumentParser(description="Fail on vulnerabilities that are not excepted.")
    parser.add_argument("ecosystem", choices=["pip", "npm"])
    parser.add_argument("report", type=Path, help="JSON written by pip-audit or npm audit")
    args = parser.parse_args()

    report = json.loads(args.report.read_text(encoding="utf-8"))
    findings = pip_findings(report) if args.ecosystem == "pip" else npm_findings(report)
    problems, notes = judge(findings, load_allowlist(), dt.date.today())
    for note in notes:
        print("excepted: " + note)
    if problems:
        print(f"\n{len(problems)} vulnerabilit{'y' if len(problems) == 1 else 'ies'} to deal with:")
        for line in problems:
            print("  " + line)
        print("\nUpgrade the package, or record an exception with a reason and an expiry date in "
              "docs/security/audit-allowlist.yml.")
        return 1
    print(f"No unexcepted vulnerabilities ({len(notes)} excepted).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
