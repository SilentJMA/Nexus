#!/usr/bin/env python3
"""Licence gate: every production dependency carries an allowed licence.

    python scripts/check_licenses.py            # exit 1 when something is not allowed
    python scripts/check_licenses.py --list     # print every dependency and its licence
    python scripts/check_licenses.py --offline  # never ask PyPI (unknown licences then fail)

What is checked:

* Python: every package in ``backend/requirements.lock``. The licence is read
  from the package installed in the interpreter running this script; for a
  package that is not installed here (it belongs to another platform) PyPI is
  asked instead.
* npm: every non-development package in ``frontend/package-lock.json``; the
  lock file carries the licence.

A licence outside the allow-list fails unless ``docs/licenses/exceptions.yml``
lists the package with a reason and a reviewer. LGPL is allowed only that way
(it is acceptable for a library used unmodified and linked dynamically, which
someone has to confirm per package).
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
import urllib.request
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY_LOCK = ROOT / "backend" / "requirements.lock"
NPM_LOCK = ROOT / "frontend" / "package-lock.json"
EXCEPTIONS = ROOT / "docs" / "licenses" / "exceptions.yml"

ALLOWED = {
    "MIT", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0", "ISC", "PSF-2.0", "0BSD",
    "Unlicense", "CC0-1.0", "MPL-2.0", "CC-BY-4.0",
}

# The many spellings packages use, mapped to SPDX identifiers.
ALIASES = {
    "mit license": "MIT", "mit": "MIT", "expat": "MIT", "mit-0": "MIT",
    "bsd": "BSD-3-Clause", "bsd license": "BSD-3-Clause", "bsd-3-clause": "BSD-3-Clause",
    "bsd 3-clause": "BSD-3-Clause", "new bsd": "BSD-3-Clause", "new bsd license": "BSD-3-Clause",
    "3-clause bsd license": "BSD-3-Clause", "modified bsd license": "BSD-3-Clause",
    "bsd-2-clause": "BSD-2-Clause", "simplified bsd": "BSD-2-Clause", "bsd 2-clause": "BSD-2-Clause",
    "apache software license": "Apache-2.0", "apache 2.0": "Apache-2.0", "apache-2.0": "Apache-2.0",
    "apache license 2.0": "Apache-2.0", "apache license, version 2.0": "Apache-2.0",
    "apache 2": "Apache-2.0", "apache": "Apache-2.0", "apache license": "Apache-2.0", "apache2": "Apache-2.0",
    "isc": "ISC", "isc license": "ISC", "isc license (iscl)": "ISC",
    "python software foundation license": "PSF-2.0", "psf": "PSF-2.0", "psf-2.0": "PSF-2.0",
    "python-2.0": "PSF-2.0", "psfl": "PSF-2.0",
    "mozilla public license 2.0 (mpl 2.0)": "MPL-2.0", "mpl-2.0": "MPL-2.0", "mpl 2.0": "MPL-2.0",
    "the unlicense (unlicense)": "Unlicense", "unlicense": "Unlicense", "the unlicense": "Unlicense",
    "cc0-1.0": "CC0-1.0", "cc0 1.0 universal (cc0 1.0) public domain dedication": "CC0-1.0",
    "cc-by-4.0": "CC-BY-4.0", "0bsd": "0BSD",
    "gnu lesser general public license v3 (lgplv3)": "LGPL-3.0-only",
    "gnu lesser general public license v3 or later (lgplv3+)": "LGPL-3.0-or-later",
    "gnu lesser general public license v2 or later (lgplv2+)": "LGPL-2.1-or-later",
    "gnu general public license v3 (gplv3)": "GPL-3.0-only",
    "gnu general public license v3 or later (gplv3+)": "GPL-3.0-or-later",
    "gnu general public license v2 (gplv2)": "GPL-2.0-only",
    "gnu general public license (gpl)": "GPL-1.0-or-later",
    "gnu affero general public license v3": "AGPL-3.0-only",
    "historical permission notice and disclaimer (hpnd)": "HPND",
    "zope public license": "ZPL-2.1",
}

_TOKEN = re.compile(r"\(|\)|\bAND\b|\bOR\b|\bWITH\b|[A-Za-z0-9.+-]+", re.IGNORECASE)


@dataclass
class Dependency:
    ecosystem: str          # python | npm
    name: str
    version: str
    licence: str            # SPDX expression, or the raw text when it could not be read, or ""
    url: str = ""
    path: str = ""          # where the installed package lives (used for notices)


# ------------------------------------------------------------------ licences

def normalise(raw: str | None) -> str:
    """One licence name as an SPDX identifier where known; the input otherwise."""
    text = (raw or "").strip()
    if not text:
        return ""
    return ALIASES.get(text.lower(), text)


def _is_expression(text: str) -> bool:
    return bool(re.search(r"\b(AND|OR|WITH)\b|\(", text))


def allowed(expression: str, allow: set[str] = ALLOWED) -> bool:
    """Is this SPDX expression satisfiable with allowed licences only?

    ``A OR B`` needs one of them, ``A AND B`` both. Anything unreadable is not allowed.
    """
    expression = expression.strip()
    if not expression:
        return False
    if not _is_expression(expression):
        return normalise(expression) in allow
    tokens = _TOKEN.findall(expression)
    if "".join(tokens).replace(" ", "") != re.sub(r"\s+", "", expression):
        return False  # contains something that is not an SPDX expression
    position = 0

    def parse_or() -> bool:
        nonlocal position
        value = parse_and()
        while position < len(tokens) and tokens[position].upper() == "OR":
            position += 1
            right = parse_and()
            value = value or right
        return value

    def parse_and() -> bool:
        nonlocal position
        value = parse_atom()
        while position < len(tokens) and tokens[position].upper() == "AND":
            position += 1
            right = parse_atom()
            value = value and right
        return value

    def parse_atom() -> bool:
        nonlocal position
        if position >= len(tokens):
            raise ValueError("unexpected end")
        token = tokens[position]
        position += 1
        if token == "(":
            value = parse_or()
            if position >= len(tokens) or tokens[position] != ")":
                raise ValueError("missing )")
            position += 1
            return value
        if token == ")" or token.upper() in ("AND", "OR", "WITH"):
            raise ValueError("unexpected " + token)
        value = normalise(token) in allow
        if position < len(tokens) and tokens[position].upper() == "WITH":
            position += 2  # a licence with an exception clause is judged by the licence
        return value

    try:
        result = parse_or()
    except (ValueError, IndexError):
        return False
    return result and position == len(tokens)


# ---------------------------------------------------------------- Python side

_LOCK_LINE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;\\]+)")


def locked_python(lock: Path = PY_LOCK) -> list[tuple[str, str]]:
    found = []
    for line in lock.read_text(encoding="utf-8").splitlines():
        match = _LOCK_LINE.match(line)
        if match:
            found.append((match.group(1), match.group(2)))
    return found


def licence_from_metadata(meta) -> str:
    """Read a licence out of core metadata: the SPDX field, then classifiers, then the free-text field."""
    expression = (meta.get("License-Expression") or "").strip()
    if expression:
        return expression
    from_classifiers = []
    for classifier in meta.get_all("Classifier") or []:
        if classifier.startswith("License ::"):
            name = classifier.split("::")[-1].strip()
            if name not in ("OSI Approved", "DFSG approved"):
                from_classifiers.append(normalise(name))
    if from_classifiers:
        unique = sorted(set(from_classifiers))
        return unique[0] if len(unique) == 1 else " AND ".join(unique)
    free_text = (meta.get("License") or "").strip()
    if free_text and len(free_text) <= 80 and "\n" not in free_text:
        return normalise(free_text)
    return ""


def _project_url(meta) -> str:
    for entry in meta.get_all("Project-URL") or []:
        label, _, url = entry.partition(",")
        if label.strip().lower() in ("homepage", "home", "source", "repository", "source code"):
            return url.strip()
    return (meta.get("Home-page") or "").strip()


def _from_pypi(name: str, version: str) -> tuple[str, str]:
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=20) as response:
        info = json.load(response)["info"]

    class _Meta(dict):
        def get_all(self, key):
            return self.get(key) or []

    meta = _Meta({
        "License-Expression": info.get("license_expression") or "",
        "Classifier": info.get("classifiers") or [],
        "License": info.get("license") or "",
    })
    return licence_from_metadata(meta), info.get("home_page") or info.get("project_url") or ""


def python_dependencies(offline: bool = False, lock: Path = PY_LOCK) -> list[Dependency]:
    result = []
    for name, version in locked_python(lock):
        licence, url, path = "", "", ""
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            dist = None
        if dist is not None and dist.version == version:
            licence, url = licence_from_metadata(dist.metadata), _project_url(dist.metadata)
            path = str(dist._path) if hasattr(dist, "_path") else ""
        elif not offline:
            try:
                licence, url = _from_pypi(name, version)
            except Exception as exc:  # no network, or the release is gone
                print(f"warning: could not read {name} {version} from PyPI ({type(exc).__name__})", file=sys.stderr)
        result.append(Dependency("python", name, version, licence, url or f"https://pypi.org/project/{name}/", path))
    return result


# ------------------------------------------------------------------- npm side

def npm_dependencies(lock: Path = NPM_LOCK) -> list[Dependency]:
    packages = json.loads(lock.read_text(encoding="utf-8")).get("packages", {})
    result = []
    for location, info in packages.items():
        if not location or info.get("dev") or info.get("link"):
            continue
        name = info.get("name") or location.split("node_modules/")[-1]
        licence = info.get("license")
        if isinstance(licence, dict):
            licence = licence.get("type")
        result.append(Dependency(
            "npm", name, str(info.get("version", "")), str(licence or "").strip().strip("()") if licence else "",
            f"https://www.npmjs.com/package/{name}", str(lock.parent / location),
        ))
    # One entry per name and version: the same package can sit in several places.
    unique = {(d.name, d.version): d for d in result}
    return sorted(unique.values(), key=lambda d: (d.name.lower(), d.version))


# ----------------------------------------------------------------- exceptions

def load_exceptions(path: Path = EXCEPTIONS) -> list[dict]:
    if not path.exists():
        return []
    import yaml

    entries = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("exceptions") or []
    problems = [
        f"{entry.get('package', '?')}: an exception needs package, ecosystem, licence, reason and reviewer"
        for entry in entries
        if not all(str(entry.get(key) or "").strip() for key in ("package", "ecosystem", "licence", "reason", "reviewer"))
    ]
    if problems:
        raise SystemExit("docs/licenses/exceptions.yml is incomplete:\n  " + "\n  ".join(problems))
    return entries


def exception_for(dep: Dependency, exceptions: list[dict]) -> dict | None:
    for entry in exceptions:
        if entry["ecosystem"] == dep.ecosystem and fnmatch.fnmatch(dep.name.lower(), str(entry["package"]).lower()):
            # The exception is for one licence: a package that changes its
            # licence has to be looked at again.
            if str(entry["licence"]).strip() == dep.licence:
                return entry
    return None


def evaluate(deps: list[Dependency], exceptions: list[dict]) -> tuple[list[str], list[dict]]:
    """Returns (violations, exceptions that were used)."""
    violations, used = [], []
    for dep in deps:
        if allowed(dep.licence):
            continue
        entry = exception_for(dep, exceptions)
        if entry is not None:
            if entry not in used:
                used.append(entry)
            continue
        what = f"licence '{dep.licence}'" if dep.licence else "no readable licence"
        violations.append(f"{dep.ecosystem}: {dep.name} {dep.version} has {what}")
    return violations, used


def main() -> int:
    parser = argparse.ArgumentParser(description="Fail when a production dependency has a licence that is not allowed.")
    parser.add_argument("--list", action="store_true", help="print every dependency and its licence")
    parser.add_argument("--offline", action="store_true", help="do not ask PyPI about packages not installed here")
    args = parser.parse_args()

    deps = python_dependencies(offline=args.offline) + npm_dependencies()
    if args.list:
        for dep in deps:
            print(f"{dep.ecosystem}\t{dep.name}\t{dep.version}\t{dep.licence or '?'}")
    exceptions = load_exceptions()
    violations, used = evaluate(deps, exceptions)

    unused = [e for e in exceptions if e not in used]
    for entry in unused:
        print(f"note: the exception for {entry['package']} ({entry['licence']}) matches nothing any more; remove it")
    pending = [e for e in used if str(e["reviewer"]).strip().lower() in ("pending", "unreviewed", "tbd")]
    for entry in pending:
        print(f"note: the exception for {entry['package']} ({entry['licence']}) has not been reviewed by a person yet")

    if violations:
        print(f"\n{len(violations)} dependenc{'y' if len(violations) == 1 else 'ies'} outside the licence allow-list:")
        for line in violations:
            print("  " + line)
        print("\nReplace the dependency, or record why it is acceptable in docs/licenses/exceptions.yml.")
        return 1
    print(f"Licences OK: {len(deps)} dependencies, {len(used)} recorded exception(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
