# 3. Database

PostgreSQL 17 with two extensions: **pgvector** (similarity search over embeddings) and
**pg_trgm** (fuzzy text matching).

## Schema updates happen by themselves

There is no migration step — not on install, not on upgrade. Every time the backend starts it
compares the database's schema version with the one the code expects and applies whatever is
missing.

```mermaid
flowchart TD
    A[Backend starts] --> B[Read schema version from database]
    B --> C{Same as the code expects?}
    C -->|yes| G[Serve requests]
    C -->|no| D[Take advisory lock]
    D --> E{Still behind?}
    E -->|"no — another worker did it"| G
    E -->|yes| F[Apply missing revisions in one transaction]
    F --> G
    B -->|cannot connect| H[Stop with: is PostgreSQL running, is DATABASE_URL correct?]
```

- An **empty database** gets every table. An **existing one** gets only what is new; data is
  never dropped.
- Several workers starting together are safe: one does the work, the rest wait and find nothing
  left to do.
- The ordered revision files in `backend/alembic/versions/` are how the app knows what "missing"
  means. They are an internal detail; nobody runs them by hand.
- `database.auto_migrate: false` turns this off for teams that want schema changes as a separate
  release step. `python -m app.schema_sync` then applies them on demand.

The extensions themselves need a database superuser, so they are created by the installer (or by
the Postgres container's init script), not by the app.

## What is stored

```mermaid
erDiagram
    users ||--o{ api_keys : has
    users ||--o{ conversations : owns
    users ||--o{ project_members : "belongs to"
    users ||--o{ invitations : sends
    users ||--o{ token_usage : incurs
    projects ||--o{ project_members : has
    projects ||--o{ project_sources : groups
    data_sources ||--o{ project_sources : "linked to"
    data_sources ||--o{ embeddings : produces
    data_sources ||--o{ entities : "mentions (graph)"
    entities ||--o{ relations : "subject / object"
    communities ||--o{ entities : clusters
    conversations ||--o{ conversation_messages : contains
    conversation_messages ||--o| query_evaluations : "scored by"
    query_evaluations ||--o{ guardrail_events : "may have"
    users ||--o{ audit_log : acts
```

| Table | Holds |
|---|---|
| `users` | Email, name, role (`admin` / `member` / `viewer`), preferences, optional per-user rate-limit and token-budget overrides |
| `api_keys` | SHA-256 hash of each key, a display prefix, last-used time. The key itself is shown once and never stored |
| `invitations` | Admin-issued invites with a token hash, role, status and expiry |
| `projects`, `project_members`, `project_sources` | Projects, who is in them, which sources they include |
| `data_sources` | Name, type, sync schedule and status, last error, watermark, and `config` — whose secret fields are encrypted |
| `slack_embeddings`, `code_embeddings`, `wiki_embeddings`, `custom_embeddings` | One row per chunk: content, summary, metadata, vector, full-text index, content hash |
| `embeddings_unified` (view) | The four tables as one, for cross-source queries |
| `entities`, `relations`, `communities` | The optional knowledge graph, with validity dates so superseded facts are ignored |
| `conversations`, `conversation_messages` | Chat history with the citations each answer used |
| `query_evaluations` | Per-answer scores, flags, the judge's verdict and the user's rating |
| `guardrail_events` | Each guardrail finding: stage, rule, action, a secret-free preview |
| `token_usage` | One row per model call: provider, model, tokens, cost in dollars |
| `audit_log` | Who did what; also the source of query analytics |
| `term_stats` | Term frequencies used by keyword ranking |

Full-text indexes over chunk content are part of the schema, so keyword search stays fast as
the index grows.

## Embedding rows

```mermaid
flowchart LR
    D[Document] --> C[Chunks]
    C --> H{Content hash changed?}
    H -->|no| S[Skip — no model call]
    H -->|yes| E[Embed]
    E --> R["Row: content, vector, tsvector, metadata, hash"]
    R --> I1[HNSW index — cosine]
    R --> I2[GIN index — full text]
    R --> I3[GIN index — trigram]
```

- The vector column's size is `providers.embedding_dim` (1536 by default, 768 for the local
  default model). Changing the embedding model to one with a different size resizes the columns
  from Settings and requires a re-sync.
- Re-syncing an unchanged document costs nothing: the hash matches and the chunk is skipped.

## Credentials at rest

Source credentials (Slack tokens, API tokens, service-account keys) are encrypted inside
`data_sources.config` with the key in `ENCRYPTION_KEY`. Non-secret fields stay readable.

```mermaid
flowchart LR
    UI[Save source] --> EN["encrypt secret fields"] --> DB[(data_sources.config)]
    DB --> RD["redact → '***'"] --> API[API response]
    DB --> DE[decrypt] --> SY[Sync / connection test]
```

- Which fields are secret is an allow-list per source type and provider.
- **Rotation:** set `ENCRYPTION_KEYS=<new>,<old>`; reads accept both, writes use the first.
- **Back up `ENCRYPTION_KEY`.** Without it, stored credentials cannot be read and each source
  has to be reconnected.

## Erasure

Deleting a user (**Administration → Users**, or `DELETE /api/users/{id}`) erases them. It works for
any user, including one with years of chat history, and runs in one transaction.

```mermaid
flowchart TD
    D[Delete user] --> G{Self, or the last admin?}
    G -->|yes| R[Refused]
    G -->|no| T[One transaction]
    T --> X[Deleted<br/>conversations and messages<br/>answer evaluations<br/>guardrail events<br/>API keys, memberships<br/>invitations sent or accepted]
    T --> A[Anonymised<br/>their audit entries: actor, address,<br/>question text and e-mail removed<br/>entries about them: e-mail removed]
    T --> K[Kept without an owner<br/>token usage numbers<br/>projects they created]
    T --> L[Audit entry erase_user<br/>names a pseudonym, never the address]
    L --> C[Commit] --> Q[Rate-limit counters cleared]
```

| Data | What happens | Why |
|---|---|---|
| Conversations, messages | deleted | the user's own text |
| `query_evaluations`, `guardrail_events` | deleted | they hold question and answer text |
| API keys, project memberships | deleted | access |
| Invitations sent by or accepted by the user | deleted | they hold e-mail addresses |
| The user's `audit_log` entries | kept, anonymised: `user_id` and address cleared; `query`, `question`, `comment`, `email`, `name` removed from `details` | the record that *something* happened is kept; who and what they typed is not |
| Other admins' audit entries about the user | kept; `email` and `name` removed from `details` | same |
| `token_usage` | kept, `user_id` cleared | cost accounting; numbers only |
| Projects the user created | kept, `created_by` cleared | the project belongs to its members |

The `erase_user` audit entry identifies the erased account by `sha256(user id)[:12]`. A second
request for the same user returns `404`.

### Backups and erasure

A dump taken before an erasure still contains the person. Nexus therefore records every erasure in
an **erasure ledger** — a random account id, a time and the pseudonym used in the audit trail,
nothing personal — and applies the ledger again whenever an older copy of the database comes back.

```mermaid
flowchart TD
    E[Admin erases a user] --> L[(erasure_ledger row)]
    E --> F[erasures.jsonl next to the dumps]
    B[Nightly backup] --> D[(dump + manifest of row counts)]
    D --> R[Restore]
    R --> S[Bring schema up to date]
    S --> A{Account in the ledger still present?}
    L --> A
    F --> A
    A -->|yes| X[Erase it again]
    A -->|no| V
    X --> V[Verify the audit chain]
```

- `make restore FROM=<file>` restores, updates the schema, re-applies erasures and verifies the
  audit chain. The backend also re-applies the ledger at every start, so a copy restored by hand
  is corrected the next time it boots; `python -m scripts.reapply_erasures` does it on demand.
- The file copy matters when the restored dump is older than the ledger rows themselves. Docker
  writes it to the backup volume (`ERASURE_LEDGER_FILE`); elsewhere set `backup.erasure_file`.
- Ledger rows are kept for `backup.ledger_retention_days` (default 210). **Keep that longer than
  your oldest backup** — the default covers the default six monthly copies.
- `make restore-drill` restores the newest dump into a scratch database, re-applies erasures,
  verifies the audit chain, compares row counts with the manifest written at backup time, prints
  `PASS` or `FAIL` and drops the scratch database. It never touches the live one. Run it every
  quarter and keep the output as evidence.

## Audit trail

`audit_log` rows written since revision 021 carry `seq`, `prev_hash`, `content_hash` and
`entry_hash`; a single-row table `audit_chain_head` holds the newest sequence number and hash and
is locked while an entry is appended, so sequence numbers have no gaps. `redacted_at` marks an
entry an erasure has anonymised. How to verify and export the trail is in
[Configuration → Audit](09_configuration.md#audit).

## Export

`GET /api/me/export` returns one JSON document with everything stored about the caller;
administrators can produce it for any user with `GET /api/admin/users/{id}/export`.

| Section | Contents |
|---|---|
| `profile` | id, e-mail, name, role, created, preferences |
| `api_keys` | name, prefix, created, last used, expiry. Never the key or its hash |
| `project_memberships` | project and role |
| `conversations` | every conversation with its messages and citations |
| `evaluations` | scores, flags, the user's rating and comment, and the text if it was stored |
| `guardrail_events` | what was blocked, redacted or flagged |
| `audit_entries` | the user's own actions |
| `token_usage` | per-call token counts and cost |
| `invitations_sent`, `policy_acceptances`, `sessions` | as named; sessions without their tokens |

The document carries `schema_version: 1`. The download is named with a pseudonym, not the address.
Each export writes an `export_user_data` audit entry. After erasure the export answers `404`.

## Retention

A background task prunes hourly:

| Data | Setting | Default |
|---|---|---|
| Query log entries | `app.query_log_retention_days` | 90 |
| Other audit entries | `app.audit_log_retention_days` | 365 |
| Token usage | `cost_caps.usage_retention_days` | 90 |
| Evaluations | `evals.retention_days` | 90 |
| Guardrail events | `guardrails.retention_days` | 90 |
| Conversations untouched this long, with their messages and the evaluations of their answers | `app.conversation_retention_days` | 0 (keep) |
| Browser sessions past their idle or absolute limit; unused sign-in states | `auth.session_idle_minutes`, `auth.session_max_hours` | 30 min, 12 h |

Each pass logs how many rows it removed per table (numbers only) and keeps running if one pass
fails. Users can also clear their own history at any time: **Ask → Delete all my conversations**,
or `DELETE /api/me/conversations` with `{"confirm": true}`.

## Backups

`./setup.sh --prod --with-backups` runs a nightly `pg_dump` (03:00 UTC by default), optionally
encrypted with `age` and pushed to S3-compatible storage, keeping 7 daily, 4 weekly and 6 monthly
copies. Each dump has a `manifest.json` beside it with row counts. `make backup` runs one now;
`make restore FROM=<file>` restores and re-applies erasures; `make restore-drill` proves the newest
dump restores (see [Backups and erasure](#backups-and-erasure)).
