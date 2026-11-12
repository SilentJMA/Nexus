# 12. Compliance

How to run Nexus where personal data, works-council agreements and audits matter. This page says
what each control does, how to switch them all on together, and what to do when someone asks to
be forgotten, asks for their data, or asks you to prove a backup works.

Nexus gives you the controls. It does not give you a legal basis, a signed impact assessment or
a processor contract; those are listed at the end.

## How the provisions map to controls

```mermaid
flowchart LR
    subgraph GDPR
        A5["Art. 5 minimisation, storage limitation"]
        A13["Art. 13 transparency"]
        A15["Art. 15 and 20 access, portability"]
        A17["Art. 17 erasure"]
        A25["Art. 25 by design and default"]
        A30["Art. 30 records of processing"]
        A32["Art. 32 security"]
        A44["Art. 44 transfers"]
    end
    A5 --> R[Retention periods]
    A5 --> P[Pseudonyms in administrator views]
    A13 --> N[AI notice and acceptable-use acceptance]
    A15 --> X[Export of everything held about a person]
    A17 --> E[Erasure, re-applied after a restore]
    A17 --> D[Removal of content deleted at the source]
    A25 --> S[Reading limited to project members]
    A25 --> G[Source classification, steward, approval]
    A30 --> C[Compliance report]
    A32 --> I[Single sign-on, sessions, key expiry, lockout]
    A32 --> T[Tamper-evident audit trail]
    A32 --> U[Pinned and scanned dependencies]
    A44 --> L[Provider allow-list and locality]
```

## What each control does

| Control | What it does | Setting | More |
|---|---|---|---|
| Project-scoped reading | People search and list only the projects they are members of; administrators see all. | `access.scope_by_project` | [Configuration](09_configuration.md#read-access) |
| Single sign-on and sessions | Sign-in through your identity provider; the browser holds only a session cookie; sessions end when idle and after a fixed time. | `auth.oidc_*`, `auth.session_idle_minutes`, `auth.session_max_hours` | [API](07_api.md#signing-in-through-the-identity-provider) |
| API-key expiry and lockout | New keys expire; repeated failed sign-ins are refused for a while. | `auth.api_key_max_age_days`, `auth.failed_auth_limit` | [API](07_api.md#authentication) |
| Retention | Conversations, the query log, evaluations, guardrail findings, usage rows and audit entries are deleted after their period. | `app.*_retention_days`, `evals.retention_days`, `guardrails.retention_days`, `cost_caps.usage_retention_days` | [Database](03_database.md) |
| Pseudonyms | Administrator views show a stable pseudonym, not a name; revealing one needs a reason and is recorded. | `privacy.pseudonymize_admin_views`, `PRIVACY_PEPPER` | [Configuration](09_configuration.md#privacy) |
| Scores without text | Quality review keeps scores, not what was asked or answered. | `evals.store_text` | [Quality and safety](10_quality-and-safety.md) |
| Transparency | A line under the question box says answers are generated; people accept your acceptable-use text before their first question. | `app.ai_notice`, `app.acceptable_use`, `compliance.require_policy_acceptance` | [Configuration](09_configuration.md) |
| Export | One file with everything held about a person. | none | below |
| Erasure | Removes a person and what they wrote; keeps anonymised records; is applied again after a restore. | `backup.ledger_retention_days` | below, [Database](03_database.md#erasure) |
| Deletion from sources | Pages, issues, files and messages deleted at the source are removed from the index. | `sync.reconcile_*`, `sync.slack_reconcile_days` | [Connectors](06_connectors.md#what-happens-when-something-is-deleted-at-the-source) |
| Source governance | Every source has a classification, a steward and a purpose; new ones wait for approval. | `governance.*` | [Configuration](09_configuration.md#source-governance) |
| Provider policy | Only the model providers and endpoints you name may be used; each is shown as local or hosted. | `compliance.allowed_providers`, `compliance.allowed_base_urls` | [Providers](05_providers.md) |
| No calls home | No version check, no interface telemetry, no fonts or scripts from other sites. | `app.update_check_enabled` | [Configuration](09_configuration.md#what-the-system-contacts) |
| Audit trail | Every administrative action is recorded in a chain that shows tampering, and can be copied to another system as it is written. | `audit.sink` | [Configuration](09_configuration.md#audit) |
| Guardrails | Credentials pasted into a question are replaced before they are stored or sent; attempts to override instructions are refused. | `guardrails.*` | [Quality and safety](10_quality-and-safety.md) |
| Supply chain | Dependencies are pinned with hashes, scanned, licence-checked and listed. | none | [Development](11_development.md#supply-chain) |
| Compliance report | The configuration, with counts, checked against the strict profile. | none | [Configuration](09_configuration.md#compliance-report) |

## The strict profile

`compliance.profile: strict` switches the controls on together. It supplies the values below for
anything `config.yaml` does not set; a value you do set wins, and the compliance report then shows
whether it still meets the profile.

| Setting | Strict value | Default |
|---|---|---|
| `access.scope_by_project` | `true` | `false` |
| `auth.session_idle_minutes` / `auth.session_max_hours` | 30 / 12 | 30 / 12 |
| `auth.api_key_max_age_days` | 180 | 0 (never) |
| `app.conversation_retention_days` | 90 | 0 (kept) |
| `app.query_log_retention_days` | 30 | 90 |
| `evals.store_text` | `false` | `true` |
| `evals.retention_days`, `guardrails.retention_days`, `cost_caps.usage_retention_days` | 30 | 90 |
| `privacy.pseudonymize_admin_views` | `true` | `false` |
| `privacy.show_top_queries_to_all` | `false` | `false` |
| `app.update_check_enabled` | `false` | `true` |
| `governance.require_source_approval` | `true` | `false` |
| `compliance.require_policy_acceptance` | `true` | `false` |
| `graph.enabled` | `false` | `false` |
| `guardrails.prompt_injection` | `block` | `block` |
| `guardrails.evidence_injection` | `flag` | `flag` |
| `search.answer_cache.enabled` | `true` | `true` |

With the strict profile Nexus **refuses to start** when `PRIVACY_PEPPER` or `SESSION_SECRET` is
missing from `.env`, or when nobody could sign in (no single sign-on and API keys turned off). It
**warns** at start when content goes to a hosted model provider and `compliance.allowed_providers`
is empty.

![Administration → Compliance: every check against the strict profile, with a mark and a word for each result](images/compliance.png)

*Administration → Compliance on a strict installation (demo data).*

### Starting a strict installation

```bash
./setup.sh --prod --hostname kb.example.com --compliance --with-backups
```

On Windows: `.\setup.ps1 -Compliance`. This copies `config.compliance.example.yaml` to
`config.yaml` and generates the secrets. `--compliance` only applies when there is no
`config.yaml` yet; for an existing installation set `compliance.profile: strict` yourself.

Then, before people sign in:

1. Configure single sign-on (`auth.oidc_*`) and map your groups to roles.
2. Name the model providers you have approved in `compliance.allowed_providers`.
3. Write your acceptable-use text (`app.acceptable_use`) and link your privacy notice
   (`app.privacy_notice_url`).
4. Before turning on project scoping for an installation that already has users, run
   `cd backend && python -m scripts.grant_all_memberships` so nobody loses access they had.
5. Open **Administration → Compliance** and work through anything marked *Fail*.

```mermaid
flowchart TD
    S["setup --compliance"] --> C[config.yaml with profile: strict]
    C --> B{PRIVACY_PEPPER and SESSION_SECRET set, and a way to sign in?}
    B -->|no| X[Does not start, and says what is missing]
    B -->|yes| R[Running]
    R --> P[Administration - Compliance]
    P --> F{Any check fails?}
    F -->|yes| W[Change the setting shown, restart]
    W --> P
    F -->|no| D[Download the report for the record of processing]
```

## Where data goes

| Data | Stays in your database | Leaves the installation when |
|---|---|---|
| Indexed content (chunks, embeddings) | yes | a chunk is sent to the **embed** provider when indexed, and to the **rerank** and **synthesize** providers when it is evidence for a question, if those providers are hosted |
| Questions and answers | yes, until retention removes them | the question goes to the **embed** and **synthesize** providers; with the model judge on, a sample of question, answer and evidence goes to the **distill** provider |
| Slack threads | yes | each thread is summarised by the **distill** provider at sync |
| Recordings | yes | only when `ingestion.transcription.provider` is a hosted service; the default transcribes on this machine |
| Source credentials | encrypted in the database | sent only to the source they belong to |
| Audit entries | yes | copied to the system you configure as `audit.sink`, if any |
| Account names and addresses | yes | never sent to a model provider |

Every capability whose provider is `ollama` or `lmstudio`, or whose endpoint resolves to a private
address, is **local**: nothing in that row leaves your network. Settings and the compliance report
show which is which. Apart from model providers and the sources you connect, a strict installation
contacts only your identity provider. See
[What the system contacts](09_configuration.md#what-the-system-contacts).

## Someone asks for their data

- The person can do it themselves: `GET /api/me/export` (signed in, or with their API key).
- An administrator can do it for them: `GET /api/admin/users/{id}/export`.

Both are API calls; there is no button for it in the web interface yet. The file is JSON and
contains their profile, conversations and messages, evaluations of their answers and any feedback
they gave, guardrail findings on their questions, API keys (names and dates, never the key or its
hash), policy acceptances and project memberships.

## Someone asks to be forgotten

1. **Administration → Users**, choose the person, **Delete**. Or `DELETE /api/users/{id}`.
2. Their conversations, evaluations, keys, memberships and invitations are deleted. Audit entries
   stay but lose who they were about and anything the person typed.
   [What is deleted and what is kept](03_database.md#erasure).
3. The erasure is written to the erasure ledger, so a backup restored later has it applied again.
4. Content *they authored in a connected source* (a Slack message, a wiki page) is not theirs alone
   and is not touched. Delete it at the source; Nexus removes it at the next deletion check, or at
   once with **Check now** on the source.

```mermaid
sequenceDiagram
    participant A as Administrator
    participant N as Nexus
    participant B as Backups
    A->>N: Delete the user
    N->>N: Delete their records, anonymise audit entries
    N->>N: Write the erasure ledger (a random id and a time)
    N->>B: Append to erasures.jsonl beside the dumps
    Note over B: Older dumps still contain the person
    A->>N: Later - restore an older dump
    N->>N: Re-apply every recorded erasure
    N->>N: Verify the audit chain
```

Keep `backup.ledger_retention_days` longer than your oldest backup.

## Operating the audit trail

- **Read it:** `GET /api/audit-log` (administrators).
- **Check it has not been altered:** `GET /api/admin/audit/verify`, or
  `cd backend && python -m scripts.verify_audit_chain` (exit 0 intact, 1 broken, naming the entry).
  Run it on a schedule and alert on a non-zero exit.
- **Keep a copy outside Nexus:** set `audit.sink` to `file`, `stdout` or `webhook`. A copy the
  application cannot rewrite is what makes the chain worth having.
- **Two things alter history on purpose:** retention removes entries older than
  `app.audit_log_retention_days` and leaves a signed checkpoint; an erasure blanks the personal
  parts of an entry and marks it. Both are visible in the verification result.

Details in [Configuration](09_configuration.md#audit).

## The quarterly restore drill

A backup that has never been restored is a hope. Every quarter:

```bash
make restore-drill
```

It restores the newest dump into a scratch database, brings the schema up to date, re-applies
erasures, verifies the audit chain, compares row counts with the manifest written at backup time,
prints `PASS` or `FAIL`, and drops the scratch database. It never touches the live one. Keep the
output with the date as evidence. [Backups and erasure](03_database.md#backups-and-erasure).

## How this is tested

`backend/tests/e2e/test_compliance_e2e.py` runs one strict installation end to end with an
in-process identity provider: the report says it is strict-ready; two people sign in through
single sign-on and accept the policy; an unapproved source will not sync; each person reads only
their own project and neither reads the audit log; a pasted credential is stored as a redaction
marker; an export contains every category and no key hash; a page deleted at the source leaves
the index; an idle session ends after 31 minutes; and with the update check off nothing is sent
to the version server. Pseudonyms and recorded reveals are covered in `tests/test_pseudonyms.py`;
backup, erasure, restore and re-erasure in `tests/test_erasure_ledger.py`.

## What only people can decide

The compliance report lists these and cannot tick them:

| Decision | Usually owned by |
|---|---|
| Data protection impact assessment completed and signed | Data protection officer |
| Legal basis for processing employee-generated content and logs | Legal, data protection officer |
| Works agreement, where required | Sponsor and works council |
| Processor contracts and transfer assessment for hosting and any hosted model provider | Legal |
| Copyright holder named in `LICENSE`; third-party licence review ([licences](../licenses/README.md)) | Legal, project owner |
| API terms reviewed for each connected service | Legal |
| Independent penetration test | Information security |
| Privacy notice and acceptable-use text approved; users briefed | Data protection officer, HR |
| Classification and steward for every source | Data stewards |
| Incident-response procedure and breach-notification owner | Information security |
| Records of processing registered | Data protection officer |
| Disk and database encryption, backup location, network egress allow-list | IT |
| Quarterly restore drill performed and signed | IT |
