"""Supply chain: licence gate, notices, lock file and the OCR licence guard (C14)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import check_licenses  # noqa: E402
import gen_notices  # noqa: E402
from check_licenses import Dependency, allowed, evaluate, normalise  # noqa: E402


@pytest.mark.parametrize("expression, ok", [
    ("MIT", True),
    ("Apache-2.0 OR GPL-3.0-only", True),          # a choice: the allowed one can be taken
    ("MIT AND GPL-3.0-only", False),               # both apply
    ("(MIT OR GPL-2.0-only) AND BSD-3-Clause", True),
    ("GPL-3.0-or-later", False),
    ("LGPL-3.0-or-later", False),                  # only through a recorded exception
    ("AGPL-3.0-only", False),
    ("Apache-2.0 WITH LLVM-exception", True),
    ("", False),
    ("BSD-3-Clause, Apache-2.0, dependency licenses", False),   # not an expression: needs a person
    ("MIT AND", False),
])
def test_allow_list_follows_the_expression(expression: str, ok: bool) -> None:
    assert allowed(expression) is ok


def test_common_spellings_are_recognised() -> None:
    assert normalise("Apache Software License") == "Apache-2.0"
    assert normalise("BSD License") == "BSD-3-Clause"
    assert normalise("Something Unheard Of") == "Something Unheard Of"


def test_a_gpl_dependency_fails_the_gate() -> None:
    deps = [Dependency("python", "fine", "1.0", "MIT"), Dependency("python", "copyleft", "2.0", "GPL-3.0-only"),
            Dependency("npm", "mystery", "0.1", "")]
    violations, used = evaluate(deps, [])
    assert len(violations) == 2 and not used
    assert "copyleft 2.0" in violations[0] and "no readable licence" in violations[1]


def test_an_exception_covers_one_licence_only() -> None:
    entry = {"package": "@img/sharp-libvips-*", "ecosystem": "npm", "licence": "LGPL-3.0-or-later",
             "reason": "dynamic use", "reviewer": "someone"}
    covered = Dependency("npm", "@img/sharp-libvips-linux-x64", "1.0", "LGPL-3.0-or-later")
    relicensed = Dependency("npm", "@img/sharp-libvips-linux-x64", "2.0", "GPL-3.0-only")
    other_ecosystem = Dependency("python", "@img/sharp-libvips-linux-x64", "1.0", "LGPL-3.0-or-later")
    assert evaluate([covered], [entry]) == ([], [entry])
    assert len(evaluate([relicensed], [entry])[0]) == 1
    assert len(evaluate([other_ecosystem], [entry])[0]) == 1


def test_incomplete_exception_is_refused(tmp_path) -> None:
    path = tmp_path / "exceptions.yml"
    path.write_text("exceptions:\n  - package: x\n    ecosystem: npm\n    licence: GPL-3.0-only\n    reason: because\n")
    with pytest.raises(SystemExit, match="reviewer"):
        check_licenses.load_exceptions(path)


def test_checked_in_exceptions_are_complete() -> None:
    entries = check_licenses.load_exceptions()
    assert any(e["package"].startswith("@img/sharp-libvips") for e in entries)


def test_every_production_npm_dependency_passes_the_gate() -> None:
    """Offline half of the gate: the npm lock file carries its own licences."""
    violations, _ = evaluate(check_licenses.npm_dependencies(), check_licenses.load_exceptions())
    assert violations == []


def test_lock_file_pins_every_requirement_with_hashes() -> None:
    lock = (ROOT / "backend" / "requirements.lock").read_text()
    locked = {name.lower().replace("_", "-") for name, _ in check_licenses.locked_python()}
    for line in (ROOT / "backend" / "requirements.txt").read_text().splitlines():
        match = re.match(r"^([A-Za-z0-9_.-]+)", line.strip())
        if match and not line.startswith("#"):
            assert match.group(1).lower().replace("_", "-") in locked, f"{match.group(1)} is not in requirements.lock"
    # An exact pin in requirements.txt and the lock must agree (a dependency
    # update that did not re-run `make lock` fails here).
    versions = {name.lower().replace("_", "-"): version for name, version in check_licenses.locked_python()}
    for line in (ROOT / "backend" / "requirements.txt").read_text().splitlines():
        pin = re.match(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?==([^\s;#]+)", line.strip())
        if pin:
            assert versions[pin.group(1).lower().replace("_", "-")] == pin.group(2), f"{pin.group(1)}: run `make lock`"
    entries = re.findall(r"^[A-Za-z0-9][A-Za-z0-9._-]*==[^\n]*\n((?:\s+--hash=sha256:[0-9a-f]{64}[^\n]*\n?)+)", lock, re.M)
    assert len(entries) == len(locked) and len(locked) > 40
    assert "/Users/" not in lock and "/private/" not in lock


def test_notices_list_exactly_what_the_lock_files_pin() -> None:
    assert gen_notices.check() == 0
    have = gen_notices.listed((ROOT / "THIRD_PARTY_NOTICES.md").read_text())
    names = {n.lower() for n, _ in have["python"]}
    assert {"fastapi", "sqlalchemy", "pydantic", "httpx", "cryptography"} <= names
    assert {"next", "react", "react-dom"} <= {n for n, _ in have["npm"]}


def test_notices_check_spots_a_stale_file(tmp_path, monkeypatch) -> None:
    stale = tmp_path / "NOTICES.md"
    text = (ROOT / "THIRD_PARTY_NOTICES.md").read_text()
    stale.write_text(re.sub(r"^\| fastapi \| [^|]+ \|", "| fastapi | 0.0.1 |", text, flags=re.M))
    monkeypatch.setattr(gen_notices, "OUTPUT", stale)
    assert gen_notices.check() == 1


def test_copyright_line_is_a_notice_not_a_sentence(tmp_path) -> None:
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "LICENSE").write_text(
        "Creative Commons\n\ncopyright and certain other rights are waived.\n\nCopyright (c) 2021 Jane Example\n"
    )
    assert gen_notices.copyright_line(Dependency("npm", "pkg", "1", "MIT", path=str(package))) == "Copyright (c) 2021 Jane Example"


# ------------------------------------------------------------------ OCR guard

def test_ocr_needs_its_licence_terms_acknowledged() -> None:
    from app.config import IngestionConfig
    from app.ingest_policy import check_ocr_terms

    class Settings:
        ingestion = IngestionConfig()

    check_ocr_terms(Settings)  # off by default: nothing to acknowledge

    Settings.ingestion = IngestionConfig(enable_ocr=True)
    with pytest.raises(RuntimeError, match="ocr_terms_acknowledged") as refusal:
        check_ocr_terms(Settings)
    assert "docs/licenses/README.md" in str(refusal.value)

    Settings.ingestion = IngestionConfig(enable_ocr=True, ocr_terms_acknowledged=True)
    check_ocr_terms(Settings)


def test_optional_requirements_name_the_licences_to_review() -> None:
    text = (ROOT / "backend" / "requirements-optional.txt").read_text()
    assert "GPL-3.0" in text and "ocr_terms_acknowledged" in text


# ------------------------------------------------------------ vulnerabilities

def test_vulnerability_gate_honours_dated_exceptions() -> None:
    import datetime as dt

    import check_vulns

    report = {"dependencies": [
        {"name": "clean", "version": "1.0", "vulns": []},
        {"name": "leaky", "version": "2.0", "vulns": [
            {"id": "PYSEC-1", "aliases": ["GHSA-aaaa-bbbb-cccc"], "fix_versions": ["2.1"]},
            {"id": "PYSEC-1", "aliases": ["GHSA-aaaa-bbbb-cccc"], "fix_versions": ["2.1"]},
        ]},
    ]}
    findings = check_vulns.pip_findings(report)
    assert len(findings) == 1 and findings[0].label == "GHSA-aaaa-bbbb-cccc"
    today = dt.date(2026, 6, 1)

    problems, _ = check_vulns.judge(findings, [], today)
    assert len(problems) == 1 and "fixed in 2.1" in problems[0]

    entry = {"id": "GHSA-aaaa-bbbb-cccc", "package": "leaky", "ecosystem": "python", "reason": "r",
             "expires": dt.date(2026, 7, 1)}
    assert check_vulns.judge(findings, [entry], today) == ([], [f"leaky 2.0: GHSA-aaaa-bbbb-cccc - fixed in 2.1 - excepted until 2026-07-01"])
    expired, _ = check_vulns.judge(findings, [{**entry, "expires": dt.date(2026, 5, 1)}], today)
    assert len(expired) == 1 and "expired" in expired[0]
    wrong_package, _ = check_vulns.judge(findings, [{**entry, "package": "other"}], today)
    assert len(wrong_package) == 1


def test_npm_gate_counts_high_and_critical_only() -> None:
    import check_vulns

    report = {"vulnerabilities": {
        "a": {"via": [{"name": "a", "severity": "moderate", "url": "https://github.com/advisories/GHSA-1111-2222-3333", "range": "<1"}]},
        "b": {"via": [{"name": "b", "severity": "critical", "url": "https://github.com/advisories/GHSA-4444-5555-6666", "range": "<2"}, "a"]},
    }}
    findings = check_vulns.npm_findings(report)
    assert [(f.package, f.label, f.severity) for f in findings] == [("b", "GHSA-4444-5555-6666", "critical")]


def test_checked_in_vulnerability_exceptions_are_complete_and_dated() -> None:
    import datetime as dt

    import check_vulns

    entries = check_vulns.load_allowlist()
    assert entries and all(isinstance(e["expires"], dt.date) and len(e["reason"]) > 20 for e in entries)


def test_images_are_pinned_and_backend_drops_privileges() -> None:
    for dockerfile in ("backend/Dockerfile", "frontend/Dockerfile", "docker/backup/Dockerfile"):
        first_from = next(l for l in (ROOT / dockerfile).read_text().splitlines() if l.startswith("FROM "))
        assert re.search(r"@sha256:[0-9a-f]{64}", first_from), f"{dockerfile} base image is not pinned by digest"
    backend = (ROOT / "backend" / "Dockerfile").read_text()
    assert "--require-hashes -r requirements.lock" in backend
    assert 'ENTRYPOINT ["./drop-privileges.sh"]' in backend
    script = (ROOT / "backend" / "drop-privileges.sh").read_text()
    assert "setpriv --reuid" in script and "/app/uploads" in script
