# 7. API

Everything the web UI does goes through this API. Base path: `/api`. Interactive reference:
`/docs` on the backend.

## Authentication

Three ways in, tried in this order. A request that presents a key or a token is judged on that
alone.

```mermaid
flowchart LR
    R[Request] --> K{DK-API-Key header?}
    K -->|yes| H[Hash and look up the key] --> U[User and role]
    K -->|no| B{Authorization: Bearer?}
    B -->|yes| O[Verify the token against the issuer's keys] --> U
    B -->|no| C{Session cookie?}
    C -->|no| X[401]
    C -->|yes| V{Known, not idle too long, not past its lifetime?}
    V -->|no| X
    V -->|yes| W{A write? Then Origin or Referer must be ours}
    W -->|no| F[403]
    W -->|yes| U
```

- **API key:** `DK-API-Key: dk_…`. Create keys under Profile → API Keys. A key is shown once.
- **Bearer token:** a token from your identity provider, when `auth.oidc_*` is configured.
- **Browser session:** with single sign-on configured, people sign in through the identity
  provider and the browser holds only an `HttpOnly` session cookie. No key is stored in the browser.
- **Key expiry:** with `auth.api_key_max_age_days` set, new keys expire after that many days; a
  creator may ask for less with `POST /api/keys {"expires_in_days": n}`, never more. An expired key
  answers `401` with `"API key expired"`, and its use is recorded (`api_key_expired_use`, at most
  once an hour per key). Profile → API Keys shows the expiry and warns under 14 days.
- **Failed attempts:** after `auth.failed_auth_limit` failures (default 20) within
  `auth.failed_auth_window_minutes` (default 10) from one address, or against one key prefix,
  further attempts answer `429` with `Retry-After`. A successful sign-in does not reset the count.
- **Roles:** `admin` (everything), `member` (query, manage sources and projects), `viewer`
  (query only). Admin-only endpoints are marked ★ below.

### Signing in through the identity provider

```mermaid
sequenceDiagram
    participant B as Browser
    participant N as Nexus
    participant I as Identity provider
    B->>N: GET /api/auth/login
    N->>N: remember state, nonce and PKCE verifier (10 minutes, single use)
    N-->>B: redirect to the provider (code challenge S256)
    B->>I: sign in
    I-->>B: redirect to /api/auth/callback with code and state
    B->>N: GET /api/auth/callback
    N->>N: state must match and is consumed
    N->>I: exchange code (client secret and PKCE verifier)
    I-->>N: ID token
    N->>N: verify signature, issuer, audience, expiry, nonce, verified e-mail
    N->>N: gates (allowed domains, required group), then create or update the user, map groups to a role
    N-->>B: session cookie (HttpOnly, SameSite=Lax, Secure over HTTPS), redirect to /
```

| Method | Path | Purpose |
|---|---|---|
| GET | `/auth/config` | public: is single sign-on on, the provider's name, the sign-in address |
| GET | `/auth/login` | start sign-in (redirects to the provider) |
| GET | `/auth/callback` | finish sign-in; a refusal is a plain page with the reason |
| POST | `/auth/logout` | end the session; returns the provider's sign-out address when it has one |
| GET ★ | `/admin/sessions` | active sessions: id prefix, user, created, last seen, address |
| DELETE ★ | `/admin/sessions/{id}` | end one session now |

Sessions end after `auth.session_idle_minutes` without activity (default 30) and
`auth.session_max_hours` after sign-in whatever the activity (default 12). Deleting a user,
changing their role, or the admin action above ends their sessions immediately. The database stores
only a hash of the session token. The ID token is not stored, and no long-lived refresh is requested.

Audit entries: `login_success`, `login_failure` (a reason code and a fingerprint of the address,
never the address), `logout`, `session_revoked`.

## Asking a question

```http
POST /api/query
DK-API-Key: dk_…
Content-Type: application/json

{ "query": "How do I ship a hotfix?", "project_ids": [], "conversation_id": null }
```

`project_ids: []` searches every project. Optional fields: `tools` (restrict retrievers),
`max_results` (1–50), `filters` (`source_types`, `source_ids`, `date_after`, `date_before`,
`metadata`).

The response is a Server-Sent Events stream:

```mermaid
sequenceDiagram
    participant C as Client
    participant S as Server
    C->>S: POST /api/query
    S-->>C: conversation {id, title}
    S-->>C: status {stage: planning → searching → reading → reranking → synthesizing}
    S-->>C: evidence {items: [{content, source_name, source_url, source_type, score}]}
    loop
        S-->>C: token {text}
    end
    S-->>C: related {questions}
    S-->>C: done {}
    S-->>C: evaluation {id, flags, judge}
```

| Event | Meaning |
|---|---|
| `conversation` | the conversation this exchange is stored in |
| `status` | progress; `cached` when the answer came from the answer cache |
| `evidence` | the numbered sources the answer may cite; items from paged documents carry `page_start` / `page_end` (or `slide_start` / `slide_end`) |
| `token` | a piece of the answer |
| `related` | suggested follow-up questions |
| `done` | the answer is complete |
| `evaluation` | the evaluation id — use it to submit feedback |
| `error` | `{code, message}`. Codes: `guardrail_blocked`, `provider_connection`, `provider_timeout`, `provider_auth`, `provider_rate_limit`, `provider_model`, `no_provider`, `unknown` |

A question refused by a guardrail is a normal `200` stream containing one `error` event with
`code: "guardrail_blocked"` and then `done`.

```bash
curl -N -X POST http://localhost:3000/api/query \
  -H "DK-API-Key: $NEXUS_KEY" -H "Content-Type: application/json" \
  -d '{"query": "How do I ship a hotfix?", "project_ids": []}'
```

## Endpoints

### Questions and history

| Method | Path | Purpose |
|---|---|---|
| POST | `/query` | ask (stream) |
| POST | `/evaluations/{id}/feedback` | rate an answer: `{rating: 1 \| -1 \| 0, comment?}` |
| GET | `/conversations` | your conversations |
| GET / PATCH / DELETE | `/conversations/{id}` | read, rename, delete |
| DELETE | `/conversations/{id}/messages/{message_id}` | delete an exchange (`mode=pair`) or everything after it (`mode=from`) |
| GET | `/queries/recent` | your recent questions (everyone's for an administrator) |
| GET | `/analytics` | question volume and source usage; `top_queries` only for administrators unless `privacy.show_top_queries_to_all` is on |

### Sources and projects

With `access.scope_by_project` on, every listing here returns only the projects the caller is a
member of and the sources linked to them; administrators see everything.

| Method | Path | Purpose |
|---|---|---|
| GET / POST | `/sources` | list, create |
| PUT / DELETE | `/sources/{id}` | update, delete |
| POST | `/sources/{id}/sync` | sync now |
| POST ★ | `/sources/{id}/approve` | approve indexing a source (when approval is required) |
| POST ★ | `/sources/{id}/reconcile` | remove documents that no longer exist at the source; `?force=true` lifts the removal limit; `409` while syncing |
| POST | `/sources/test-connection` | test a config before saving (`source_id` reuses stored secrets) |
| POST | `/sources/{id}/validate` | test a saved source |
| GET / POST / DELETE | `/uploads`, `/uploads/{id}` | files for custom sources |
| GET / POST | `/projects` | list, create |
| PUT / DELETE | `/projects/{id}` | update, delete |
| GET / PUT | `/projects/{id}/sources` | list or replace a project's sources |
| POST / DELETE | `/projects/{id}/sources/{source_id}` | add or remove one |

### Account

| Method | Path | Purpose |
|---|---|---|
| GET / PUT | `/me` | profile and preferences |
| GET / POST / DELETE | `/keys`, `/keys/{id}` | API keys |
| GET | `/usage` | your requests and tokens against your limits |
| DELETE | `/me/conversations` | delete all your conversations; body `{"confirm": true}` |
| GET | `/me/export` | everything held about you, as one JSON download (5 per hour) |
| GET | `/policy` | the AI notice, privacy link, acceptable-use text and version, and whether you have accepted |
| POST | `/me/policy-acceptance` | accept the current policy version |
| GET / POST | `/notifications`, `/notifications/read` | sync failures and other notices |

### Administration ★

| Method | Path | Purpose |
|---|---|---|
| GET / POST | `/users` | list, create |
| PATCH / DELETE | `/users/{id}` | change role or limits, remove |
| GET / POST | `/invitations` | list, send |
| POST / DELETE | `/invitations/{id}/resend`, `/invitations/{id}` | resend, revoke |
| GET / PUT | `/settings` | providers, search and cache settings |
| POST | `/settings/test-provider`, `/settings/provider-models` | check a provider, list its models |
| GET | `/analytics/cost` | spend today and over a window, by user and provider |
| GET | `/admin/quality/summary` | scores, answer rate, trend, flags, unanswered questions, guardrail counts |
| GET | `/admin/quality/evaluations` | evaluated answers (`days`, `flag`, `feedback`, `review`, `limit`, `offset`) |
| GET | `/admin/quality/guardrail-events` | guardrail findings |
| GET | `/admin/users/{id}/export` | the same export for any user |
| POST | `/admin/privacy/reveal` | who a pseudonym is: `{pseudonym, reason}`; recorded |
| GET | `/admin/policy-acceptances` | who has accepted the current policy version, and the share |
| GET | `/admin/compliance/report` | configuration, counts and checks against the strict profile; `?format=md` for Markdown |
| GET | `/admin/audit/verify` | is the audit chain intact; which sink is configured; events dropped |
| GET | `/audit-log` | who did what; each entry carries `user` (the actor's e-mail, `null` once erased) |
| GET / POST | `/graph/stats`, `/graph/communities/rebuild` | knowledge graph |

### Public

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | liveness |
| GET | `/version` | running version and whether an update exists |
| GET / POST | `/setup/status`, `/setup/create-admin` | first-run setup (only while no admin exists) |
| GET / POST | `/invitations/lookup/{token}`, `/invitations/accept` | accept an invitation |

Public endpoints are rate-limited per IP address. `/metrics` (Prometheus) is served by the
backend outside `/api` and is not exposed through the production proxy.

## Limits and headers

```mermaid
flowchart LR
    Q[Request] --> A["X-RateLimit-Limit / Remaining / Reset"]
    Q --> B["X-Nexus-Tokens-Used / Budget"]
    Q --> C["X-Nexus-Cost-Warning (near the daily ceiling)"]
```

`429` means a limit was reached: requests per hour, your daily token budget, or the instance's
daily cost ceiling. The body says which.

## Errors

| Status | Meaning |
|---|---|
| 400 / 422 | the request is malformed — the `detail` field says how |
| 401 | missing or invalid credentials |
| 403 | your role may not do this, or (with project scoping) the project is outside what you can read |
| 404 | not found (or not yours, including a source outside your projects) |
| 428 | accept the acceptable-use policy first (`detail.code` = `policy_acceptance_required`) |
| 409 | conflicts with current state, e.g. a sync is already running |
| 429 | a rate, token or cost limit |
