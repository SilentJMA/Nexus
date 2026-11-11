# 7. API

Everything the web UI does goes through this API. Base path: `/api`. Interactive reference:
`/docs` on the backend.

## Authentication

```mermaid
flowchart LR
    R[Request] --> K{DK-API-Key header?}
    K -->|yes| H[Hash → look up key] --> U[User + role]
    K -->|no| B{Authorization: Bearer?}
    B -->|yes| O[Verify OIDC token against issuer keys] --> U
    B -->|no| X[401]
```

- **API key:** `DK-API-Key: dk_…`. Create keys under Profile → API Keys. A key is shown once.
- **OIDC:** a bearer token from your identity provider, when `auth.oidc_*` is configured. A
  first-time user is created with `auth.default_role`.
- **Roles:** `admin` (everything), `member` (query, manage sources and projects), `viewer`
  (query only). Admin-only endpoints are marked ★ below.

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
| `evidence` | the numbered sources the answer may cite |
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
| GET | `/admin/policy-acceptances` | who has accepted the current policy version, and the share |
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
