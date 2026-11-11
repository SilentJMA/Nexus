# Licences

Nexus is MIT-licensed. It is built on open-source software that stays under its own licences;
[`THIRD_PARTY_NOTICES.md`](../../THIRD_PARTY_NOTICES.md) lists every package, its licence and its
copyright line.

## What is allowed

A production dependency may be used without further review when its licence is one of:

`MIT`, `BSD-2-Clause`, `BSD-3-Clause`, `Apache-2.0`, `ISC`, `PSF-2.0`, `0BSD`, `Unlicense`,
`CC0-1.0`, `MPL-2.0`, `CC-BY-4.0`.

`LGPL-3.0` is acceptable only for a library used unmodified and loaded dynamically, and only with
an entry in [`exceptions.yml`](exceptions.yml) saying so. Anything else - GPL and AGPL in
particular - fails the gate.

```mermaid
flowchart TD
    D[Each production dependency] --> L{Licence on the allow-list?}
    L -->|yes| OK[Passes]
    L -->|"a choice (A OR B)"| C{One of them allowed?}
    C -->|yes| OK
    C -->|no| E
    L -->|no, or unreadable| E{Entry in exceptions.yml for this package and this licence?}
    E -->|yes| W[Passes, and is listed on every run until a person has reviewed it]
    E -->|no| F[Gate fails]
```

Run it with `make licenses`; CI runs it on every pull request. "Production dependency" means
everything in `backend/requirements.lock` and every non-development package in
`frontend/package-lock.json`.

## Recording an exception

Add an entry to `exceptions.yml` with the package, the exact licence it declares, why this use is
acceptable, and who reviewed it. An entry covers that one licence: if the package changes its
licence, the gate fails again.

The entries recorded when the gate was switched on have `reviewer: pending`. The gate passes with
them but prints each one on every run. They are a list of things for a person to read, not a
decision that has been made.

## Optional OCR packages

`backend/requirements-optional.txt` can install `surya-ocr` and `marker-pdf` for scanned PDFs.
Their code is GPL-3.0-or-later and their model weights are under a modified OpenRAIL-M licence that
limits commercial use. Check the current terms in each project's repository before use. They are
not installed by default, are outside the gate above, and Nexus will not start with
`ingestion.enable_ocr: true` unless `ingestion.ocr_terms_acknowledged: true` is also set.

## Vulnerability exceptions

Separate from licences: `docs/security/audit-allowlist.yml` lists known vulnerabilities that are
tolerated until a date, each with a reason. `make audit` and CI fail on anything not listed and on
any entry past its date.

## Open items for a person

These need a decision by someone with the authority to make it; nothing in the code depends on
them.

| Item | What is needed |
|---|---|
| Copyright holder | `LICENSE` says "Copyright (c) 2026" and names nobody. Name the person or organisation that holds the copyright. |
| Model licences | Decide which model licences are acceptable for this installation (embedding, reranking, generation and speech models each carry their own terms) and keep that list next to this file. Nexus does not check model licences. |
| Licence exceptions | Review each `reviewer: pending` entry in `exceptions.yml` and put a name on it, or replace the dependency. |
| Vulnerability exceptions | Each entry in `docs/security/audit-allowlist.yml` says "not yet assessed" where nobody has checked whether Nexus is reachable through the flaw. Assess or upgrade before the entries expire. |
