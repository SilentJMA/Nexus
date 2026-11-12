# 9. Install and configure

## Install

| You are on | Do this | You need |
|---|---|---|
| **macOS** | double-click `Nexus.command` | Homebrew — the launcher installs the rest after asking |
| **Windows** | double-click `Nexus.bat` | Docker Desktop |
| **Linux** | `./setup.sh` | Docker, *or* Python 3.12+, Node 20+ and PostgreSQL with pgvector |
| **A server, for a team** | `./setup.sh --prod --hostname kb.example.com` | Linux, Docker with Compose 2.24+, DNS pointing at the server, one LLM provider key |

```mermaid
flowchart TD
    A[Start setup] --> B[Check this machine]
    B --> C{Anything missing?}
    C -->|yes| D["Print each problem with the command that fixes it"] --> E[You fix it, run setup again] --> B
    C -->|no| F[Create .env and config.yaml — never overwrite existing ones]
    F --> G[Generate secrets and a database password]
    G --> H{Mode}
    H -->|local| I[Install dependencies; create database if needed]
    H -->|docker / prod| J[Build and start containers]
    I & J --> K[App starts and brings its database schema up to date]
    K --> L[Open the URL → Create Admin Account]
```

There is **no database migration step**, on install or upgrade. The app does it itself each time
it starts ([3. Database](03_database.md)).

### Modes

| Mode | Flag | Runs | For |
|---|---|---|---|
| Local | `--local` (add `--start` to launch) | backend and frontend natively with hot reload; Postgres and Redis from Docker if it is running, otherwise the PostgreSQL already on the machine | trying it out, development |
| Docker | `--docker` | everything in containers on localhost | a single machine, no toolchain |
| Production | `--prod --hostname <fqdn>` | containers behind Caddy with automatic HTTPS; only ports 80 and 443 exposed | a team |

The first run asks which mode (or pass a flag); the choice is saved as `NEXUS_MODE` in `.env`.

### When something is missing

Setup stops and lists every problem with the fix for your system:

```
Checking this machine for a local install:
  ✓ Python 3.12.4 (python3.12)
  ✗ Node.js 20 or newer is required (found v18.19.0)
      fix: sudo apt-get install -y nodejs
  ✗ The pgvector extension is not installed
      fix: sudo apt-get install -y postgresql-16-pgvector
  ! Redis is not running — the app works, but without rate limits or shared caches
      sudo apt-get install -y redis-server && sudo systemctl enable --now redis-server

  2 problem(s) to fix first. Run the 'fix:' command under each ✗, then run this again.
```

`✗` blocks the install. `!` is something setup works around, or that only limits a feature. If a
port Nexus wants (3000, 8000, 5432, 6379) is taken in Docker mode, setup picks the next free one
and records it in `.env`.

### Everyday commands

| macOS / Linux | Windows | Does |
|---|---|---|
| `./setup.sh doctor` | `Nexus.bat doctor` | check the machine and the install; changes nothing |
| `./setup.sh status` | `Nexus.bat status` | what is running and where |
| `./setup.sh update --check` | — | say whether a newer version exists; changes nothing |
| `./setup.sh update` | `Nexus.bat update` | get the latest version safely and restart on it |
| `./setup.sh stop` | `Nexus.bat stop` | stop; data is kept |
| `./dev.sh` | `npm run dev` | (local mode) start backend and frontend |

## Updating

Admins see a banner in the app when the repository has something newer. Installing it is one
command, and it is built not to lose anything:

```mermaid
flowchart TD
    A["./setup.sh update"] --> B[Fetch and compare with the repository]
    B --> C{Anything new?}
    C -->|no| Z[Already up to date]
    C -->|yes| D{History diverged?}
    D -->|yes| S[Stop — nothing changed, says how to keep your commits]
    D -->|no| E["Snapshot: .env, config.yaml, database dump"]
    E --> F[Set local edits aside]
    F --> G[Fast-forward to the new version]
    G --> H{Edits re-apply cleanly?}
    H -->|yes| I[Edits put back]
    H -->|no| J[Edits stay saved in the stash; new version left clean]
    I & J --> K[Reinstall / rebuild and restart — the app updates its own schema]
```

- `.env`, `config.yaml`, uploaded files and the database are never part of the download.
- Snapshots go to `.nexus-setup/backups/<date>/` (the five most recent are kept).
- The command prints how to return to the previous version.
- `--check` only reports; `--no-restart` downloads without restarting.

## Production

```mermaid
flowchart LR
    I((Internet)) -->|443| C[Caddy — TLS, HSTS]
    C -->|"/api/*"| B[Backend ×4 workers]
    C -->|everything else| F[Frontend]
    B --> P[(PostgreSQL)]
    B --> R[(Redis)]
    BK[Backup — nightly] --> P
    PM[Prometheus] --> B
    G[Grafana] --> PM
    subgraph internal [Not reachable from outside]
        B
        F
        P
        R
        BK
        PM
    end
```

```bash
./setup.sh --prod --hostname kb.example.com --with-backups --with-observability
```

- In a terminal, setup asks for whatever is missing — hostname, a provider key, a contact email
  for certificate notices — and writes it to `.env` on the server. With `--yes` it never prompts
  and fails with the line to add instead.
- Certificates are issued automatically on the first HTTPS request; DNS must already point at
  the server.
- `--compliance` starts from `config.compliance.example.yaml` (the strict profile; see
  [Compliance](12_compliance.md)). Only for a new `config.yaml`.
- `--with-backups` adds a nightly database dump with retention. Set `BACKUP_S3_*` for off-site
  copies and `BACKUP_ENCRYPTION_KEY` to encrypt them.
- `--with-observability` adds Prometheus and Grafana with a dashboard and alerts.
- The production choices are saved in `.env`, so plain `docker compose logs -f backend` and
  `./setup.sh update` act on the production stack.

**Before inviting people:** back up `ENCRYPTION_KEY`; review `cost_caps.daily_usd_ceiling` and
`rate_limits`; create the admin account.

**Sizing:** about 8 vCPU / 32 GB RAM / NVMe for roughly 300 concurrent users.
`make load-test` (k6) measures it on your hardware.

## Configuration files

| File | Holds | Committed? |
|---|---|---|
| `.env` | secrets and ports: provider keys, `ENCRYPTION_KEY`, `SESSION_SECRET`, database password | never |
| `config.yaml` | behaviour: providers and models, search tuning, limits, guardrails, evaluation | never (it is yours) |
| `config.example.yaml`, `config.local.example.yaml`, `config.prod.example.yaml` | starting points setup copies from | yes |

`config.yaml` may reference environment variables as `${NAME}` or `${NAME:-default}`.

### `.env`

| Variable | Purpose |
|---|---|
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY` | provider keys |
| `ENCRYPTION_KEY` | encrypts stored source credentials — **back it up** |
| `SESSION_SECRET` | signs session cookies |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` / `POSTGRES_PORT`, `DATABASE_URL` | database |
| `REDIS_URL` | Redis location |
| `FRONTEND_PORT`, `BACKEND_PORT` | ports on this machine |
| `PROD_HOSTNAME`, `LETSENCRYPT_EMAIL` | production hostname and certificate contact |
| `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` | single sign-on |
| `BACKUP_*` | backup schedule, retention, encryption, off-site storage |
| `ERASURE_LEDGER_FILE` | append-only record of erasures kept next to the dumps (Docker sets `/backups/erasures.jsonl`) |
| `LOG_FORMAT=json` | structured logs |

### `config.yaml`

| Block | Controls | Notable keys |
|---|---|---|
| `providers` | which model does which job | `embed`, `distill`, `rerank`, `synthesize`, `embedding_dim` |
| `search` | retrieval and synthesis | `rrf_k`, `retriever_weights`, `rerank_enabled`, `rerank_top_n`, `rerank_timeout_s`, `max_results_per_source`, `age_decay`, `answer_cache` |
| `rate_limits` | requests per hour and tokens per day, per role | `admin`, `member`, `viewer`, `anon_requests_per_minute` |
| `cost_caps` | instance-wide spending | `daily_usd_ceiling`, `warn_at_fraction` |
| `guardrails` | request and answer safety | see [10. Quality and safety](10_quality-and-safety.md) |
| `evals` | answer evaluation | see [10. Quality and safety](10_quality-and-safety.md) |
| `sync` | concurrent syncs; removing content deleted at the source | `max_concurrent_scheduled`, `max_concurrent_manual`, `reconcile_every_n_syncs` (24), `reconcile_max_delete_fraction` (0.5), `slack_reconcile_days` (0 = off) |
| `ingestion` | files, recordings, and where sources may fetch from | `enable_ocr`, `ocr_terms_acknowledged` (required with `enable_ocr`; see [licences](../licenses/README.md)), `transcription.*`, `allowed_internal_hosts`, `local_path_roots`, `describe_tables` (off; the distill model describes each table so questions in words find it), `describe_tables_max_per_sync` (200) |
| `graph` | knowledge graph | `enabled`, `max_chunks_per_sync` |
| `auth` | sign-in | `oidc_*`, `default_role`, `allow_api_keys`, `invite_expiry_days`, `invite_allowed_domains` |
| `database` | connection pool | `url`, `pool_size`, `max_overflow`, `auto_migrate` |
| `compliance` | profile, policy acceptance, provider allow-list | `profile` (`standard` or `strict`; see [Compliance](12_compliance.md)), `require_policy_acceptance`, `allowed_providers`, `allowed_base_urls` |
| `app` | retention | `query_log_retention_days`, `audit_log_retention_days`, `stale_sync_timeout_minutes` |
| `backup` | erasure records used after a restore | `ledger_retention_days` (default 210; keep it longer than your oldest backup), `erasure_file` |

Provider and search settings can also be changed from **Settings** in the UI.

## Where sources may fetch from

Sources may only fetch public `http(s)` addresses. Loopback and private-network addresses are
refused unless listed in `ingestion.allowed_internal_hosts` (a hostname, `*.corp.example`, or a
network such as `10.20.0.0/16`) — list your intranet Confluence or self-hosted Jira there.
Cloud-metadata addresses are always refused. The same rule applies to **Test connection**.
Local folders can be ingested only inside `ingestion.local_path_roots`.

## What the system contacts

Everything Nexus reaches outside its own containers, and how to stop it.

| When | Destination | Purpose | How to block |
|---|---|---|---|
| Run time | your model provider (`api.openai.com`, `api.anthropic.com`, `openrouter.ai`, or your own host) | embeddings, reranking, answers, transcription | use a local provider; restrict with `compliance.allowed_providers` and `allowed_base_urls` |
| Run time | each connected source (Slack, Atlassian, GitHub, Google, Notion, Linear, web pages) | fetching content to index | do not connect the source; `ingestion.allowed_internal_hosts` governs internal hosts |
| Run time | `api.github.com` | update check, hourly, administrators only | `app.update_check_enabled: false` (no request is made) |
| Run time | your identity provider | validating sign-in tokens | leave single sign-on unconfigured |
| Run time | the browser | nothing third-party: fonts and scripts are served by Nexus itself | n/a |
| Install and build | package registries (PyPI, npm), container registries | dependencies and base images | build once and move the images |
| Install | model hub, on first use of local transcription | the speech model | set `ingestion.transcription.enabled: false`, or pre-load the model |
| Build | none for fonts or usage data | the Inter font is bundled; framework telemetry is off (`NEXT_TELEMETRY_DISABLED=1`) | already blocked |

On a network with an egress allow-list, the run-time rows are the ones to permit.

## Single sign-on

Without it, people sign in by pasting a personal API key. With it, they use your identity provider
and the browser stores no key.

1. Register an application (confidential client, authorisation-code flow) with your identity
   provider. Redirect address: `https://<host>/api/auth/callback`.
2. Put the client id and secret in `.env` (`OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`).
3. In `config.yaml` set `app.url` to `https://<host>` and fill in `auth`:

```yaml
auth:
  oidc_provider: keycloak
  oidc_issuer: https://login.example.com/realms/acme
  role_mapping: {nexus-admins: admin, nexus-readers: viewer}   # highest match wins
  default_role: member
  bootstrap_admin_email: you@example.com    # becomes an admin at first sign-in
```

| Key | Default | Meaning |
|---|---|---|
| `auth.groups_claim` | `groups` | the claim that lists a user's groups |
| `auth.role_mapping` | `{}` | group to role; no match gives `default_role` |
| `auth.sync_role_on_login` | `true` | name and mapped role are re-applied at each sign-in |
| `auth.allowed_email_domains` | `[]` | only these domains may sign in |
| `auth.require_group` | empty | only members of this group may sign in |
| `auth.bootstrap_admin_email` | empty | first sign-in of this address is an admin, so a fresh install has one |
| `auth.session_idle_minutes` | 30 | sign-out after inactivity |
| `auth.session_max_hours` | 12 | sign-out after this long regardless |
| `auth.api_key_max_age_days` | 0 | new API keys expire after this many days; 0 = never |
| `auth.failed_auth_limit` / `failed_auth_window_minutes` | 20 / 10 | failed sign-ins per address and per key prefix before `429` |

Multi-factor authentication, password rules and leaver handling stay with the identity provider.
API keys keep working for scripts and the MCP server.

## Audit

Every administrative and security-relevant action writes an audit entry. Entries form a hash
chain, so a changed or removed entry is detectable, and can be copied to another system as they
are written.

### Events

| Action | Written when |
|---|---|
| `login_success`, `login_failure`, `logout`, `session_revoked` | single sign-on; a failure carries a reason code and a fingerprint of the address |
| `create_key`, `revoke_key`, `api_key_expired_use` | API key created, revoked, or used after it expired |
| `create_user`, `update_user`, `role_changed`, `erase_user` | account changes; `erase_user` names a pseudonym |
| `export_user_data`, `delete_my_history` | a data export; a user clearing their history (count only) |
| `policy_accepted` | acceptable-use policy accepted (version) |
| `privacy_reveal` | an administrator looked up a pseudonym (with the reason) |
| `create_source`, `update_source`, `delete_source`, `sync_source`, `source_approved` | source changes (field names, never credentials) |
| `source_reconciled` | content deleted at the source was removed, or the pass was refused (counts and the reason) |
| `create_project`, `delete_project` | project changes |
| `update_settings` | settings changed: section and key names only, never values |
| `guardrail_block` | a question was refused (the rule only; the text is not in the audit trail) |
| `query` | a question was asked |
| `retention_checkpoint` | old entries are about to be removed by retention |

### Integrity

```mermaid
flowchart LR
    E1[entry 1<br/>hash h1] --> E2[entry 2<br/>prev h1, hash h2] --> E3[entry 3<br/>prev h2, hash h3] --> H[head: seq 3, h3]
    E2 -.->|changed, removed or reordered| X[verification fails at entry 2]
```

```bash
cd backend && python -m scripts.verify_audit_chain   # exit 0 intact, 1 broken (prints the entry)
```

`GET /api/admin/audit/verify` returns the same result. Two things legitimately alter history and
verification understands both: **erasure** removes a person from their entries (the entry keeps its
place in the chain and is marked redacted), and **retention** writes a `retention_checkpoint` naming
the newest entry it removes, after which verification starts. Entries written before this feature
have no sequence number and are not covered.

Someone who can rewrite the whole table could rebuild a consistent chain. Export entries so a
copy exists outside the database:

| `audit.sink` | Behaviour |
|---|---|
| `none` | nothing is exported (default) |
| `stdout` | one JSON line per event on the backend's standard output, for a log collector |
| `file` | appended to `audit.file_path` |
| `webhook` | batches posted to `audit.webhook_url`, signed with `X-Nexus-Signature: sha256=<HMAC-SHA256 of the body with audit.webhook_secret>` |

Each event carries `ts`, `seq`, `action`, `actor` (a user id, or a pseudonym when
`privacy.pseudonymize_admin_views` is on; never an address), `resource`, `details` and
`entry_hash`. Guardrail findings are exported too, with `action: "guardrail"`. An entry is exported
only once its transaction commits. A slow or failing sink never delays a request: events queue in
memory (`audit.queue_size`), are retried with backoff, and beyond the limit the oldest is dropped
and counted in the `nexus_audit_sink_dropped_total` metric.

## Source governance

| Key | Default | Meaning |
|---|---|---|
| `governance.require_source_approval` | `false` | a new source does not sync until an administrator approves it; a steward becomes mandatory |
| `governance.max_classification` | `restricted` | the most sensitive classification that may be approved |

See [Before you connect a source](06_connectors.md#before-you-connect-a-source).

## Read access

By default every signed-in user can search and list every project and source, and the app says so
in a startup warning. `access.scope_by_project: true` limits each user to the projects they are a
member of.

```mermaid
flowchart TD
    U[User] --> R{Role}
    R -->|admin| ALL[Reads every project and source]
    R -->|member or viewer| M[Reads projects they have a membership in]
    M --> S[A source is readable when it is linked to a readable project]
    S --> Q[Ask: searches the selected projects<br/>empty selection = all readable projects<br/>a project outside the scope = 403]
    S --> L[Projects, Sources, uploads, usage counts,<br/>graph counts: readable ones only]
    S --> C[Answer cache: keyed by the effective scope,<br/>so answers are never shared across scopes]
```

| Situation | Behaviour with scoping on |
|---|---|
| A question with no projects selected | searches every project the user can read, never "everything" |
| A question naming a project the user cannot read | `403`, nothing is searched |
| A user with no memberships | answers "no matching documents"; lists are empty |
| A source linked to no project | visible to administrators only. The person who creates a source can still attach it to a project they edit; until then only they (by its id) and administrators can act on it |
| A source in someone else's project, addressed by id | `404` |
| An old conversation whose project the user has since lost | the stored text and citations stay readable; nothing is searched again |
| The MCP server | acts as one user: it needs `NEXUS_MCP_API_KEY`, refuses to start without it, and sees only that user's projects. `ripgrep_code` is unavailable because cloned repositories are not tied to projects |

**Turning it on for an existing installation**

```bash
cd backend
python -m scripts.grant_all_memberships --dry-run   # what would be added
python -m scripts.grant_all_memberships             # every non-admin user joins every project
```

Then set `access.scope_by_project: true`, restart, and remove memberships project by project.
Per-document permissions from the source systems are not mirrored: access is per project.

## Privacy

What one person asks is not shown to another:

| Data | Who sees it |
|---|---|
| Audit log | administrators |
| Recent questions | each user sees their own; administrators see all |
| "Most asked" list (Home, Usage) | administrators; everyone when `privacy.show_top_queries_to_all: true` |
| Question volume, source usage | every signed-in user (counts only) |

`privacy.pseudonymize_admin_views: true` goes further and hides identities from administrators
too; see [Pseudonymised administrator views](10_quality-and-safety.md#pseudonymised-administrator-views).

Transparency settings (the AI notice, the privacy-notice link and the acceptable-use policy) are
described in [Quality and safety](10_quality-and-safety.md#transparency).

Retention periods for every kind of stored data are listed in
[Database](03_database.md#retention); `app.conversation_retention_days` (default 0, keep) sets how
long chat history lives.

## Compliance report

**Administration → Compliance** shows how this installation is configured and checks it against
the strict profile. The same report is available as JSON or Markdown:

```bash
curl -H "DK-API-Key: $NEXUS_KEY" "http://localhost:3000/api/admin/compliance/report?format=md"
cd backend && python -m scripts.compliance_report --format md      # --strict exits 1 when a check fails
```

```mermaid
flowchart LR
    C[config.yaml and .env] --> R[Report]
    D[(Database: counts only)] --> R
    R --> K[Checks against the strict profile: PASS, FAIL or N/A]
    R --> M[Markdown for the record of processing]
    K --> P[Administration - Compliance page]
```

It lists: version and commit; sign-in mode, session limits and API-key lifetime; whether reading
is limited to project members; for each capability the provider, model, whether it runs locally or
is hosted, and whether policy allows it; what the installation contacts; every source with its
classification, whether it has a steward and approval, its last sync and last deletion check;
every retention period; evaluation and guardrail settings; pseudonymisation; how many people have
accepted the policy; users by role; active and expired API keys; whether the audit chain is intact
and where it is exported; and the last backup when the backup volume is mounted.

It contains settings and counts only: no credential, no e-mail address (a steward is shown as
"assigned"; an address typed into a source's purpose is removed), and no question or document
text. It ends with the decisions the software cannot make for you.

Each check gives the setting, its current value, the recommended value and a one-line reason.
`strict_ready` is true when no check fails. A retention of `0` means "keep for ever" and fails.
Session limits are `N/A` without single sign-on; the provider allow-list is `N/A` when nothing is
hosted.

## Limits and cost

```mermaid
flowchart TD
    Q[Question] --> A{"Requests this hour under the role limit?"}
    A -->|no| X[429]
    A -->|yes| B{"User tokens today under budget?"}
    B -->|no| X
    B -->|yes| C{"Instance spend today under the ceiling?"}
    C -->|no| X
    C -->|yes| D[Answer] --> E[Record exact tokens and cost per model call]
```

| Role | Requests / hour | Tokens / day |
|---|---|---|
| admin | 10 000 | 10 000 000 |
| member | 200 | 1 000 000 |
| viewer | 60 | 250 000 |

An admin can override either number for one user. `GET /api/analytics/cost` shows spend by user
and provider. These limits need Redis.

## Running models locally

A fresh local install points at Ollama with `nomic-embed-text` (embeddings, 768 dimensions),
`llama3.2:3b` (summaries, reranking, evaluation) and `qwen2.5:7b-instruct` (answers); setup
downloads any that are missing. LM Studio works the same way with `provider: lmstudio`. From
inside containers, a model server on the host is `http://host.docker.internal:<port>`.

## Monitoring

`/metrics` exposes, among others: query duration by stage, query errors by kind, model latency
and tokens, cache hits and misses, database pool usage, active syncs and sync errors, evaluation
scores, and guardrail events. The bundled Grafana dashboard charts them and alerts on error
rate, latency, pool saturation and sync failures.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Setup page never shows "Create Admin Account" | the backend is not running — look at its output; `./setup.sh doctor` |
| Backend exits with *Cannot reach the database* | PostgreSQL is not running, or `DATABASE_URL` is wrong |
| Questions fail with a provider error | the message names the cause (key, model, connection); fix it under Settings → LLM Providers |
| A source shows an error | open it for the message; **Test connection** shows the failing step |
| Limits are not enforced | Redis is not reachable — the backend log says so |
| Answers ignore a source | it is not in the selected project, or its sync has not finished |
