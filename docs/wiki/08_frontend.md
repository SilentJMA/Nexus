# 8. Frontend

A Next.js 15 application (React 19, Tailwind CSS 4), rendered in the browser.

## Navigation

Five destinations in the sidebar. Three are sections whose pages are siblings, switched with
the tab bar under the top bar; the top bar shows where you are as *Section / Page*.

```mermaid
flowchart LR
    subgraph Sidebar
        H[Home]
        A[Ask]
        K[Knowledge]
        I[Insights]
        AD[Administration]
    end
    H --> P1["/ — dashboard"]
    A --> P2["/query — chat"]
    K --> T1["Sources | Projects"]
    I --> T2["Usage | Quality ★"]
    AD --> T3["Settings | Users ★"]
```

The whole structure lives in `src/lib/navigation.ts`. The sidebar, the breadcrumb and the tab
bar (`components/SectionTabs.tsx`, rendered once by the layout) all read from it, so adding or
moving a page is a one-line change. Admin-only pages (★) are left out for everyone else, and a
section with a single visible page shows no tabs.

## Pages

```mermaid
flowchart TD
    S["/setup — create admin or enter a key"] --> D["/ — Dashboard"]
    I["/invite/[token] — accept an invitation"] --> D
    D --> Q["/query — Knowledge Base (chat)"]
    D --> SO["/sources — list, sync, edit"]
    SO --> SA["/sources/add — connect a source"]
    D --> P["/projects"]
    D --> AN["/analytics"]
    D --> AD["/admin — users and invitations ★"]
    D --> QL["/quality — answer quality and guardrails ★"]
    D --> ST["/settings — providers, search, language"]
    D --> PR["/profile — account, API keys, usage"]
```

★ admin only — hidden from the sidebar for everyone else.

| Page | What it is for |
|---|---|
| Dashboard | counts, source health, recent questions, first-run onboarding |
| Ask | ask questions; choose the projects to search with a checklist (search, Select all, Clear, Apply); stop an answer mid-stream; streamed answers with citation chips, progress steps, follow-ups, thumbs up / down, conversation history |
| Sources | every source with status, last sync, schedule, document count; sync, edit, delete; grouped by project |
| Add Source | a catalogue of what you can connect (GitHub, Slack, Jira, Linear, Confluence, Google Drive, web pages, documents, audio & video), then only the fields that source needs; **Test connection** shows each check; uploads show live status |
| Projects | totals at a glance; each project opens in place to show its sources with health, document counts and a **Sync all** action |
| Analytics | question volume, top questions, documents per source |
| Users | roles, invitations, per-user limits |
| Quality | scores over time, answers needing review, unanswered questions, guardrail events — see [10. Quality and safety](10_quality-and-safety.md) |
| Settings | LLM providers, search and cache tuning, language |
| Profile | name, preferences, API keys, your usage |

## Screens

All screens show demo data.

### Home

![Home: questions, documents, source health, recent conversations](images/dashboard.png)

### Ask

A streamed answer with numbered citations, follow-up questions, and thumbs up / down. The project
picker narrows what a question searches.

![Ask: an answer with citations](images/ask-answer.png)

![Ask: choosing which projects to search](images/ask-scope.png)

### Knowledge

![Sources](images/sources.png)

![Add Source: the catalogue](images/add-source.png)

![Projects, one opened to show its sources](images/projects.png)

### Insights

![Usage](images/usage.png)

![Quality](images/quality.png)

### Administration

![Settings: LLM providers](images/providers.png)

![Users](images/users.png)

### Dark theme

![Home in the dark theme](images/dashboard-dark.png)

## How the browser reaches the API

```mermaid
sequenceDiagram
    participant B as Browser
    participant N as Next.js server
    participant A as Backend
    B->>N: GET /query (page)
    B->>N: POST /api/query (same origin)
    N->>A: forwarded to BACKEND_INTERNAL_URL
    A-->>N: event stream
    N-->>B: event stream (unbuffered)
```

The browser never needs the backend's address. `next.config.ts` rewrites `/api/*` to
`BACKEND_INTERNAL_URL` (default `http://localhost:8000`; `http://backend:8000` in containers).
This is why the content-security policy can be `connect-src 'self'`, and why the UI works from
any machine that can reach it. `NEXT_PUBLIC_API_URL` exists only for an API on a different
origin; when set, its origin is added to the policy.

## Structure

```
frontend/src/
  app/            one folder per page
  components/     Sidebar, Header, SourcesTable, MarkdownMessage, ConversationList, …
  lib/
    api.ts        the only place that calls fetch: headers, errors, fallbacks, types
    i18n.tsx      language context and t()
    locales/      en, fr, es, de, ar
```

- **`lib/api.ts` is the single seam to the backend.** Every endpoint is a small typed function.
  Reads accept a fallback so a page renders while the backend is unavailable; writes throw an
  `ApiError` carrying the server's message. A `401` clears the stored key and returns to setup.
- **The API key** lives in `localStorage` (`nexus-api-key`) and is sent as `DK-API-Key`.
- **Streaming:** the Knowledge Base page reads the event stream itself and updates one message
  as events arrive.

## Answer rendering

```mermaid
flowchart LR
    T[token events] --> M[Markdown renderer]
    E[evidence event] --> C["[n] → citation chip linking to the source"]
    M --> C
    V[evaluation event] --> F[thumbs up / down under the answer]
    R[related event] --> K[follow-up chips]
    X[error event] --> ER[message chosen by error code, with a hint]
```

## Languages

`t("key")` looks up the active language, then English, then shows the key — so a missing
translation never breaks a page. Arabic switches the whole layout to right-to-left. To add a
language: copy `locales/en.ts`, translate it, and register it in `i18n.tsx`.

## Styling

The look is deliberately quiet: a cool-grey canvas so white panels read as distinct surfaces,
hairline borders instead of shadows, compact 36 px controls, and one accent colour (cobalt)
reserved for primary actions and the current location. All of it is tokens in
`src/app/globals.css` — to rebrand, change `--primary`, `--ring` and `--info` in both themes.
Shell dimensions are tokens too (`--shell-header`, `--shell-sidebar`).


Colours are CSS variables defined once for light and dark themes and exposed to Tailwind
(`bg-card`, `text-muted-foreground`, `border-border`, `text-primary`, `text-destructive`). Use
those rather than literal colours so both themes stay correct. Semantic status colours
(emerald = good, amber = attention, red = problem) are used consistently for scores and health.

## Signing in

`/setup` asks the API how this installation signs people in (`GET /api/auth/config`). With single
sign-on it shows one button, "Sign in with <provider>", and hides the key field; the browser then
holds only an `HttpOnly` session cookie that page scripts cannot read. Without it, the page takes a
personal API key and keeps it in `localStorage` as before. Every request is sent with credentials;
a `401` returns the user to `/setup`; **Log out** calls `POST /api/auth/logout` and then leaves
through the provider's sign-out page when there is one.

## Source governance on screen

Add Source has a "Responsibility and sensitivity" card (classification, steward, purpose). The
Sources table shows the classification as a badge with a symbol as well as a colour, and replaces
the sync status with "Awaiting approval" for a source that may not sync yet. **Governance** in a
row's menu opens a dialog to edit the three fields; for an administrator it also offers
**Save and approve**.

## Different users, different worlds

The pages do not filter anything themselves: Projects, Sources, the project picker on Ask, uploads
and the usage counts render what the API returns, and the API returns only what the signed-in user
can read when project scoping is on. Selecting a project you have lost access to produces the
API's `403` message in the chat.

## No third-party assets

The interface loads nothing from another origin. The Inter font is bundled in `src/fonts` (SIL Open
Font License, licence file alongside) and exported once from `src/lib/font.ts`; framework usage
data is disabled in `next.config.ts`, the image and the install scripts. A test
(`backend/tests/test_no_external_assets.py`) fails if a hosted font loader or an external script,
stylesheet or font URL appears under `src/`.

## Security headers

`next.config.ts` sets a content-security policy, `X-Frame-Options: DENY`, `nosniff`, a strict
referrer policy and a permissions policy on every page. HSTS is added by the production proxy,
only over HTTPS.
