<!-- PAGE_ID: diekg_07_api -->
<details>
<summary>📚 Relevant source files</summary>

The following files were used as context for generating this wiki page:

- [routes.py:1-225](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L1-L225)
- [auth.py:1-88](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/auth.py#L1-L88)

</details>

# API Reference

> **Related Pages**: [[System Architecture|02_architecture.md]], [[Search Pipeline|04_search-pipeline.md]]

> **Implementation note:** most CRUD handlers in `routes.py` are thin adapters over the [repository layer](02_architecture.md#repository-layer-for-data-access) — they parse the request, call one repository method, and shape the response. Domain-rule failures (unknown id, last-admin protection, invite expiry, …) are raised as `DomainError`s inside the repositories and mapped to their HTTP status/detail by a single handler in `main.py`, so the status codes documented below come from that central mapping. The query, analytics, and settings endpoints still hold their logic inline.

---

<!-- BEGIN:AUTOGEN diekg_07_api_authentication -->
## Authentication

DieKG supports two authentication methods, checked in order ([auth.py:24-65](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/auth.py#L24-L65)):

### API Key Authentication

Send the `DK-API-Key` header with a raw API key. The server hashes it with SHA-256 and looks up the hash in the `api_keys` table ([auth.py:30-45](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/auth.py#L30-L45)):

```bash
curl -H "DK-API-Key: dk_live_abc123..." https://localhost:8000/api/sources
```

### OIDC Bearer Token

Send a standard `Authorization: Bearer <token>` header with a JWT from a configured OIDC provider (Google, Okta, Azure AD) ([auth.py:47-60](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/auth.py#L47-L60)):

```bash
curl -H "Authorization: Bearer eyJhbGci..." https://localhost:8000/api/sources
```

> **Note**: OIDC JWT validation is implemented in `_validate_oidc_token` (`backend/app/api/auth.py`). Setting `auth.oidc_issuer` in `config.yaml` turns it on: the backend fetches the issuer's JWKS with a 1-hour cache and verifies the token signature, issuer, and audience (RS256/ES256) via `python-jose`. First-login users are auto-provisioned by the `email` claim with `auth.default_role`.

### Role-Based Access

The `require_role()` dependency enforces role-based access on endpoints ([auth.py:67-88](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/auth.py#L67-L88)). Roles are hierarchical:

| Role | Access Level |
|------|-------------|
| `admin` | Full access — manage users, projects, sources, settings |
| `member` | Read/write access to assigned projects |
| `viewer` | Read-only access to assigned projects |

Creating, updating, syncing or deleting sources, projects and uploads requires `member` or `admin`. Changing an existing project (rename, delete, linking sources) additionally requires being an `admin` or `member` of that project in `project_members` — creators are enrolled automatically; instance admins may change any project. `GET /api/projects` returns `can_edit` per project so the UI can hide what the caller may not change. Instance settings — including `POST /api/settings/test-provider` and `/api/settings/provider-models`, which can send the stored LLM keys to the given `base_url` — are admin-only. Changing a wiki or Jira source's `base_url` requires re-entering its credential (the `***` placeholder is rejected with `400`), so a stored token is never sent to a new server.

Sources: [auth.py:1-88](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/auth.py#L1-L88)
<!-- END:AUTOGEN diekg_07_api_authentication -->

---

<!-- BEGIN:AUTOGEN diekg_07_api_endpoints -->
## Endpoints

### Health Check

```
GET /api/health
```

Returns server status. No authentication required ([routes.py:27-30](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L27-L30)).

**Response**: `200 OK`
```json
{"status": "healthy", "version": "0.1.0"}
```

### Query Knowledge Base

```
POST /api/query
```

Runs the hybrid search pipeline and streams results via SSE ([routes.py:77-128](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L77-L128)).

**Request Body**:
```json
{
  "query": "How does the auth middleware work?",
  "project_ids": ["uuid-1", "uuid-2"],
  "conversation_id": "uuid-or-null"
}
```

`project_ids` may be empty to search every project. Omit `conversation_id` to start a new conversation; pass one to continue it (recent turns are fed to the synthesizer).

**Response**: `200 OK` with `Content-Type: text/event-stream`

See [SSE Streaming Protocol](#sse-streaming-protocol) below for event format.

### Conversations (chat history)

```
GET    /api/conversations            # newest first: id, title, project_ids, message_count, updated_at
GET    /api/conversations/{id}       # + messages[] with role, content, citations
PATCH  /api/conversations/{id}       # {"title": "..."} rename
DELETE /api/conversations/{id}
```

### Current User

```
GET /api/me                          # id, email, name, role, created_at, preferences
PUT /api/me                          # {"name"?, "preferences"?} — preferences are merged (timezone, default_project_id, results_per_query, notifications)
```

### Users (admin)

Full CRUD over member accounts (admin role required):

```
GET    /api/users                    # [{id, email, name, role, created_at}]
POST   /api/users                    # {email, name, role} → provision a member manually
PUT    /api/users/{id}               # {name?, role?} — cannot demote the last remaining admin
DELETE /api/users/{id}               # remove a user (also clears their issued invitations)
```

### Invitations

Email invitations styled after the Metronic team-members flow. Admin endpoints require the admin role; the `lookup` and `accept` endpoints are **public** so an invitee can redeem a link before they have an account.

```
GET    /api/invitations                     # ?status_filter=pending — [{id, email, name, role, status, invited_by, created_at, expires_at}]
POST   /api/invitations                      # {invites: [{email, name?, role?}]} → {created: [...], errors: [...]}
POST   /api/invitations/{id}/resend          # re-issue the link and reset the expiry window
DELETE /api/invitations/{id}                 # revoke (status → revoked)
GET    /api/invitations/lookup/{token}       # PUBLIC — {email, name, role, status, valid, expired}
POST   /api/invitations/accept               # PUBLIC — {token, name?} → provisions the User, marks the invite accepted
```

`POST /api/invitations` skips emails that already belong to a user, refreshes any outstanding pending invite instead of duplicating it, and enforces the `auth.invite_allowed_domains` allow-list and `auth.invite_expiry_days` window. The accept link is `/invite/<token>` on the frontend.

### Notifications

```
GET  /api/notifications              # {items: [{id, kind, title, description, created_at, read, href}], unread}
POST /api/notifications/read         # mark everything read
```

Notifications are derived on the fly from source sync state (failed, stale, completed) and the user's recent audit events, filtered by the user's notification preferences.

### Settings

```
GET  /api/settings                   # general, llm_providers, search, auth, notifications (secrets redacted as ****)
PUT  /api/settings                   # any of app | server | providers | search | auth (admin, written to config.yaml + hot reload) | notifications (per user)
POST /api/settings/test-provider     # {capability, provider, model, api_key?, base_url?} → {ok, latency_ms, detail | error}
GET  /api/providers/status           # {ready: bool, problems: {capability: reason}} — any authenticated user
```

`/api/providers/status` reports every capability (embed, distill, rerank,
synthesize) that can't run yet, for example
`{"ready": false, "problems": {"embed": "'embed' uses openai but no API key is set."}}`.
The frontend uses it for the provider-setup banner and the onboarding wizard.

The `search` section covers the full pipeline tuning: `rrf_k`, rerank settings, retriever weights,
age decay, context shaping (`context_expansion_top_n`, `synthesis_max_chars_per_item`,
`synthesis_max_total_chars`) and the opt-in `answer_cache` block (`enabled`, `project_ids`,
`similarity_threshold`, `ttl_seconds`, `max_entries_per_scope`). PUT clamps each value server-side
before writing it to `config.yaml`.

### Sync

```
POST /api/sources/{id}/sync          # start a background sync now (409 if already running or providers not set up)
POST /api/sources/test-connection    # validate a source config before saving (per-URL strategy for web sources)
```

A sync needs the `embed` capability (and `distill` for Slack sources). If
either can't run, the endpoint returns **409** with an actionable `detail`, e.g.
*LLM providers are not set up: 'embed' uses openai but no API key is set.
Configure them in Settings → LLM Providers before syncing.* Scheduled syncs
record the same message on the source instead of failing with a traceback.

### List Sources

```
GET /api/sources
```

Returns all data sources with sync status ([routes.py:131-155](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L131-L155)).

**Response**: `200 OK`
```json
[
  {
    "id": "uuid",
    "name": "engineering-slack",
    "source_type": "slack",
    "sync_status": "idle",
    "last_sync_at": "2024-07-01T12:00:00Z",
    "documentCount": 1523
  }
]
```

### Create Source

```
POST /api/sources
```

Creates a new data source connector ([routes.py:157-185](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L157-L185)).

**Request Body**:
```json
{
  "name": "engineering-slack",
  "source_type": "slack",
  "config": {
    "workspace": "mycompany",
    "channels": ["engineering", "incidents"],
    "token": "xoxb-..."
  }
}
```

### List Projects

```
GET /api/projects
```

Returns all projects the authenticated user has access to ([routes.py:188-210](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L188-L210)).

### Create Project

```
POST /api/projects
```

Creates a new project scope ([routes.py:212-225](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L212-L225)).

**Request Body**:
```json
{
  "name": "Platform Team KB",
  "description": "Knowledge base for the platform engineering team"
}
```

Sources: [routes.py:27-225](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L27-L225)
<!-- END:AUTOGEN diekg_07_api_endpoints -->

### Additional endpoints (added by the production-readiness map)

| Method / Path | Auth | Purpose |
|---|---|---|
| `GET /metrics` | none (internal-only) | Prometheus scrape endpoint. Emits 9 `nexus_`-prefixed metrics (query latency histograms, LLM latency + tokens, cache hit rates, DB pool state, active syncs, community rebuild). The reverse proxy 404's this externally |
| `GET /api/usage` | user | Current rate-limit + token-budget usage for the calling user — role tier or per-user override, requests used in the current 1h window, tokens used today |
| `GET /api/analytics/cost?days=<n>` | admin | Instance-wide LLM $ spend today + over a window + top-10 users + spend-by-provider + configured `daily_usd_ceiling` / `warn_at_fraction`. Backs the admin cost dashboard |
| `GET /api/graph/stats` | user | Counts across the graph tables: entities, live relations, superseded relations, communities |
| `POST /api/graph/communities/rebuild` | admin | Fire-and-forget: tries a `pg_try_advisory_lock`, then schedules a background task that runs Louvain community detection + LLM summaries. Returns `{status: "started"}`; second concurrent call returns 409 |

**Response headers on every request** (via `SecurityHeadersMiddleware`): `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Content-Security-Policy` (strict-ish, `frame-ancestors 'none'`), `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy` (geolocation/camera/microphone off), and `Strict-Transport-Security` when the request came in over TLS.

**Rate-limit response headers** (`/api/query` and other tiered endpoints): `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset` on both the 200 path and the 429 path; `X-Nexus-Tokens-Used` and `X-Nexus-Tokens-Budget` when the token-budget check runs; `Retry-After` on breach.

---

<!-- BEGIN:AUTOGEN diekg_07_api_sse-streaming -->
## SSE Streaming Protocol

The `/api/query` endpoint uses Server-Sent Events (SSE) to stream results in real time ([routes.py:86-118](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L86-L118)):

```mermaid
sequenceDiagram
    participant C as Client
    participant S as Server

    C->>S: POST /api/query
    S-->>C: event: status data: "searching"
    Note right of S: Pipeline running
    S-->>C: event: evidence data: [...]
    Note right of S: Top results found
    loop Token by token
        S-->>C: event: token data: "The"
        S-->>C: event: token data: " auth"
        S-->>C: event: token data: " middleware"
    end
    S-->>C: event: done data: ""
```

### Event Types

| Event | Data Format | Description |
|-------|------------|-------------|
| `conversation` | `{"id": "...", "title": "..."}` | Sent first; the conversation this exchange belongs to |
| `status` | `{"stage": "planning" \| "searching" \| "synthesizing"}` | Pipeline stage |
| `evidence` | `{"items": [...]}` | Top evidence chunks with `source_name`, `source_url`, `source_type`, `score` |
| `token` | `{"text": "..."}` | Chunk of the streaming answer (Markdown with `[n]` citations) |
| `done` | `{}` | Pipeline completion |
| `error` | `{"message": "..."}` | Synthesis failed |

### Client Example (JavaScript)

```javascript
const response = await fetch('/api/query', {
  method: 'POST',
  headers: {
    'Content-Type': 'application/json',
    'DK-API-Key': 'dk_live_abc123...'
  },
  body: JSON.stringify({ query: 'How does auth work?', project_id: '...' })
});

const reader = response.body.getReader();
const decoder = new TextDecoder();

while (true) {
  const { done, value } = await reader.read();
  if (done) break;

  const lines = decoder.decode(value).split('\n');
  for (const line of lines) {
    if (line.startsWith('event: ')) {
      const event = line.slice(7);
      // Handle event type
    }
    if (line.startsWith('data: ')) {
      const data = line.slice(6);
      // Handle event data
    }
  }
}
```

Sources: [routes.py:86-118](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L86-L118)
<!-- END:AUTOGEN diekg_07_api_sse-streaming -->

---
