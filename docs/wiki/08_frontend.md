<!-- PAGE_ID: diekg_08_frontend -->
<details>
<summary>📚 Relevant source files</summary>

The following files were used as context for generating this wiki page:

- [layout.tsx](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/src/app/layout.tsx)
- [page.tsx](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/src/app/page.tsx)
- [query/page.tsx](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/src/app/query/page.tsx)
- [sources/page.tsx](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/src/app/sources/page.tsx)
- [projects/page.tsx](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/src/app/projects/page.tsx)
- [settings/page.tsx](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/src/app/settings/page.tsx)
- [profile/page.tsx](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/src/app/profile/page.tsx)
- [globals.css](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/src/app/globals.css)
- [api.ts](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/src/lib/api.ts)

</details>

# Frontend Architecture

> **Related Pages**: [[API Reference|07_api.md]], [[System Architecture|02_architecture.md]]

---

<!-- BEGIN:AUTOGEN diekg_08_frontend_pages -->
## Pages

DieKG's frontend is built with Next.js 15 using the App Router. All pages are client-rendered (`"use client"`) with a shared layout that provides the sidebar and header.

| Route | File | Description |
|-------|------|-------------|
| `/` | `page.tsx` | **Dashboard** — greeting + ask box, failing-source banner, stat cards (7-day questions with sparkline, documents, source health, projects), 7-day activity chart with most-asked questions, recent conversations, sources table with coverage and one-click sync (auto-refreshes) |
| `/query` | `query/page.tsx` | **Knowledge Base** — persisted chat history sidebar (`ConversationList`: open, rename, delete), multi-project scope (`MultiProjectSelector`), GFM Markdown answers with numbered citation chips (`MarkdownMessage`), SSE status indicators, copy/retry, citation side panel. Deep links: `?q=<question>` asks, `?c=<conversation id>` opens |
| `/sources` | `sources/page.tsx` | **Data Sources** — Metronic-style table with sortable headers, search/filter bar, checkbox selection, 3-dot action menus (sync/edit/delete), pill status badges. Add Source modal with project assignment and file upload dropzone |
| `/projects` | `projects/page.tsx` | **Projects** — Card grid showing project name, description, member count, source count with create/edit modals |
| `/analytics` | `analytics/page.tsx` | **Analytics** — Query volume, top queries and source usage from `audit_log` (7/30/90-day ranges) |
| `/settings` | `settings/page.tsx` | **Settings** — controlled form with a sticky side navigation (General, LLM Providers, Search, Authentication, Notifications), per-section dirty tracking, sticky save/discard bar, validation, per-capability "Test connection", equivalent-YAML preview, read-only for non-admins. The **Search** tab also tunes context shaping and the opt-in answer cache (enable, match threshold, TTL, max entries, and per-project opt-in chips); provider capability cards lay out at most two fields per row so nothing is truncated |
| `/profile` | `profile/page.tsx` | **Profile** — Metronic-style hero (cover banner, avatar, role, and Projects / API Keys / Member-since stat tiles) over three tabs. **Profile**: a read-only Personal Info summary beside the editable name / timezone / default-project / results-per-query form. **API Keys**: create/revoke table. **Activity**: a timeline of the most recent audit-log actions with neutral bullets, an Auto-refresh toggle (silent 15 s re-poll), a year-filter rail, and an All-time reset. Supports `?tab=api-keys` deep linking |
| `/admin` | `admin/page.tsx` | **Members & roles** — full user CRUD (create/edit-role/delete with a last-admin guard), an inline role `<select>` per row, a pending-invitations panel (copy link / resend / revoke), and an **Invite people** modal (multi-email repeater with per-row roles, Metronic team-members style) |
| `/invite/[token]` | `invite/[token]/page.tsx` | **Accept invitation** — PUBLIC full-screen page; looks up the token, shows the granted role and email, takes the invitee's name, and provisions their account via `/api/invitations/accept` |

### Layout Structure

The root layout (`layout.tsx`) wraps all pages with:
- `Sidebar` component (left navigation, collapsible)
- `Header` component (top bar with search, project selector, user menu)
- `UpdateBanner` (admins, new release available) and `ProviderSetupBanner` (until every LLM capability is usable) above the page content
- Main content area with responsive padding

Dark mode is toggled via a class on `<html>` and persisted to `localStorage` with the key `nexus-dark-mode`.

`/settings?tab=<id>` (e.g. `?tab=providers`) opens a specific Settings tab; the provider banner and the onboarding wizard link there.

Sources: [layout.tsx](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/src/app/layout.tsx), [page.tsx](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/src/app/page.tsx)
<!-- END:AUTOGEN diekg_08_frontend_pages -->

---

<!-- BEGIN:AUTOGEN diekg_08_frontend_components -->
## Components

All shared components live in `frontend/src/components/`:

```mermaid
classDiagram
    class Sidebar {
        -collapsed: boolean
        -darkMode: boolean
        +toggleCollapse()
        +toggleDarkMode()
        +navItems: NavItem[]
    }

    class Header {
        -searchQuery: string
        +ProjectSelector
        +NotificationBell
        +UserDropdown
    }

    class StatsCard {
        +title: string
        +value: string
        +change: number
        +icon: ReactNode
    }

    class SourcesTable {
        +sources: Source[]
        +onSync(id)
        +onEdit(id)
        +onDelete(id)
    }

    class SearchBar {
        +onSearch(query)
        +placeholder: string
        +loading: boolean
    }

    class AnswerPanel {
        +answer: string
        +streaming: boolean
        +sources: Evidence[]
    }

    class CitationPanel {
        +citations: Citation[]
        +onCitationClick(id)
    }

    class ProjectSelector {
        +projects: Project[]
        +activeProject: Project
        +onSelect(project)
    }

    Header --> ProjectSelector
    SearchBar --> AnswerPanel
    AnswerPanel --> CitationPanel
```

### Component Details

| Component | Key Props | Behavior |
|-----------|-----------|----------|
| **Sidebar** | `collapsed`, `darkMode` | Collapses from 280px to 80px with hover-expand. Navigation grouped into sections (Content, Insights, System) with headers. Stores state in `localStorage` (`diekg-sidebar-collapsed`) |
| **Header** | — | Fixed top bar. Contains search input, ProjectSelector dropdown, notification bell, and user avatar dropdown |
| **StatsCard** | `title`, `value`, `change`, `icon` | Dashboard metric card. Shows percentage change with color coding (green positive, red negative) |
| **SourcesTable** | `sources: Source[]` | Metronic-style data table with sortable column headers, search input, status filter dropdown, checkbox selection, and 3-dot action menus (Sync/Edit/Delete). Pill status badges with colored dots |
| **SearchBar** | `onSearch`, `loading`, `variant` | Query input. `variant="chat"` renders bottom-anchored chat-style input for the Knowledge Base page |
| **CitationPanel** | `citations`, `collapsible` | Expandable list of source citations. Each shows source name, type, and a preview snippet. Inline in chat messages and in the side panel |
| **OnboardingWizard** | `onComplete` | Shown on the dashboard when there are no projects or sources. Steps: project → source (type + connection details: repos/token, Slack bot token/channels, or URLs; linked to the new project) → first sync. "Skip this step" on the source step, "Use the full form" jumps to `/sources/add`. The sync step fetches `/api/providers/status` and disables "Start sync" with a warning while `embed` (or `distill` for Slack) can't run |
| **ProviderSetupBanner** | — | Non-dismissible warning in the layout listing the unconfigured capabilities, with a "Configure providers" link to `/settings?tab=providers`. Re-checks on every navigation, so it disappears right after saving |
| **UpdateBanner** | — | Dismissible admin banner when a newer GitHub release exists |
| **ProjectSelector** | `projects`, `activeProject` | Dropdown in the header to switch the active project context. Filters all data views |

Sources: [Sidebar.tsx](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/src/components/Sidebar.tsx), [Header.tsx](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/src/components/Header.tsx)
<!-- END:AUTOGEN diekg_08_frontend_components -->

---

<!-- BEGIN:AUTOGEN diekg_08_frontend_type-system -->
## Type System and API

### Core Types (`frontend/src/lib/api.ts`)

| Type | Key Fields | Notes |
|------|-----------|-------|
| `Source` | `id`, `name`, `type`, `status`, `documentCount`, `lastSync`, `lastError` | `status` is `"healthy" \| "warning" \| "error"` (never `"ok"`). Uses `documentCount` (not `embeddings`) |
| `Project` | `id`, `name`, `description`, `memberCount`, `sourceCount` | |
| `ConversationSummary` / `ConversationDetail` | `id`, `title`, `project_ids`, `message_count`, `updated_at`, `messages[]` | Chat history |
| `Citation` | `id`, `source_type`, `source_name`, `url`, `snippet` | Built from SSE `evidence` items |
| `CurrentUser` | `id`, `email`, `name`, `role`, `preferences` | From `/api/me` |
| `Notification` | `id`, `kind`, `title`, `description`, `created_at`, `read`, `href` | Header bell menu |
| `AppSettings` | `general`, `llm_providers`, `search`, `auth`, `notifications` | Mirrors `/api/settings` |

All pages read live data; there is no mock data left in `api.ts`.

### API Functions

| Function | Return Type | Description |
|----------|------------|-------------|
| `fetchSources()` / `createSource()` / `syncSource(id)` / `deleteSource(id)` | — | Source CRUD and on-demand sync |
| `fetchProjects()` / `addSourceToProject(projectId, sourceId)` | — | Project scope management |
| `queryKnowledgeBase(query, projectIds, conversationId?)` | `ReadableStream<Uint8Array>` | Opens SSE connection to `/api/query` |
| `fetchConversations()` / `fetchConversation(id)` / `renameConversation(id, title)` / `deleteConversation(id)` | — | Chat history |
| `fetchMe()` / `updateMe(body)` | `CurrentUser` | Profile and preferences |
| `fetchNotifications()` / `markNotificationsRead()` | — | Header notifications (a failed poll returns `null` and keeps the previous list) |
| `fetchSettings()` / `updateSettings(sections)` / `testProvider(body)` | — | Settings page |
| `fetchAnalytics(days)` / `fetchDashboardStats()` | — | Dashboard and Analytics |
| `uploadFile(file, tags?)` | `Promise<UploadedFile>` | Uploads a file via FormData POST to `/api/uploads` |

Sources: [api.ts](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/src/lib/api.ts)
<!-- END:AUTOGEN diekg_08_frontend_type-system -->

---

<!-- BEGIN:AUTOGEN diekg_08_frontend_styling -->
## Styling and Theming

### CSS Architecture

DieKG uses Tailwind CSS v4 with custom CSS variables defined in `globals.css`. The design system follows the Metronic UI kit aesthetic.

### CSS Variables

Variables are defined on `:root` for light mode and `.dark` for dark mode:

| Variable Category | Examples | Purpose |
|-------------------|----------|---------|
| **Base** | `--background`, `--foreground`, `--card`, `--card-foreground` | Page and component backgrounds |
| **Sidebar** | `--sidebar-bg`, `--sidebar-foreground`, `--sidebar-active`, `--sidebar-hover-bg`, `--sidebar-border` | Sidebar-specific theming |
| **Brand** | `--primary`, `--primary-foreground`, `--accent`, `--accent-foreground` | Brand colors |
| **Status** | `--destructive`, `--muted`, `--muted-foreground` | Status indicators and muted text |
| **Borders** | `--border`, `--input`, `--ring` | Form and layout borders |

### Tailwind Integration

Custom CSS variables are mapped to Tailwind tokens via the `@theme inline` block in `globals.css`. This enables usage like `bg-sidebar` or `text-primary` throughout components.

Custom font sizes beyond Tailwind defaults:
- `text-2sm`: `0.8125rem` (13px)
- `text-2xs`: `0.6875rem` (11px)

### Form Inputs

All form inputs use the `.form-input` class defined in `globals.css`, which provides consistent styling for borders, focus rings, padding, and dark mode adaptation.

### Dark Mode

Dark mode is class-based (`.dark` on `<html>`), toggled via the Sidebar's dark mode button, and persisted to `localStorage` (`diekg-dark-mode`). All color tokens are redefined under the `.dark` selector.

### localStorage Keys

| Key | Purpose |
|-----|---------|
| `nexus-sidebar-collapsed` | Sidebar collapse state (boolean) |
| `nexus-dark-mode` | Dark mode preference (boolean) |
| `nexus-locale` | UI language |
| `nexus-api-key` | API key used for requests (set by the setup page) |
| `nexus-onboarding-complete` | Onboarding wizard finished or skipped |
| `nexus-update-dismissed` | Release version whose update banner was dismissed |
| `nexus-project` / `nexus-query-projects` | Active project / Knowledge Base project scope |

Sources: [globals.css](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/src/app/globals.css)
<!-- END:AUTOGEN diekg_08_frontend_styling -->

---

## Internationalization (i18n)

> Manually maintained (not autogenerated). The UI is fully localized into **English, French, Spanish, German, and Arabic**, selected per browser with no build step or server round-trip.

### Architecture

A lightweight React context in [`src/lib/i18n.tsx`](../../cerebras-knowledge/frontend/src/lib/i18n.tsx) wraps the app inside `layout.tsx` (`<I18nProvider>`), chosen over `next-intl`'s `[locale]` routing because the app is fully client-rendered and the locale is a UI preference rather than a URL concern.

- **`useI18n()`** exposes `{ locale, setLocale, t, dir }`.
- **`t(key, vars?)`** resolves the key against the active locale, then falls back to English, then to the key itself — so an untranslated string renders in English instead of breaking. Interpolation replaces `{name}` placeholders (e.g. `t("dash.questions", { n: 3 })`).
- Dictionaries are one file per locale under [`src/lib/locales/`](../../cerebras-knowledge/frontend/src/lib/locales) (`en.ts`, `fr.ts`, `es.ts`, `de.ts`, `ar.ts`), ~615 keys each, imported and assembled into the `DICTS` map. English (`en.ts`) is the source of truth.
- The provider restores the saved locale on mount and mirrors it onto `document.documentElement` (`lang` + `dir`).

### Right-to-left (Arabic)

Selecting Arabic sets `dir="rtl"` on `<html>`. Because the components are authored with CSS **logical properties** (`ps-`/`pe-`, `ms-`/`me-`, `start-`/`end-`, `border-s`/`border-e`), the whole layout — sidebar, header, tables, forms, menus — mirrors automatically with no per-component RTL code.

### Where users set the language

| Surface | Notes |
|---------|-------|
| **Settings → Language tab** | A card of language tiles. Rendered *outside* the admin-gated `<fieldset>`, so every user can change their own language even though the rest of Settings is admin-only. |
| **Header user menu** | A quick language switcher (flag + endonym) for one-click access from anywhere. |

The choice persists in `localStorage` under `nexus-locale` (same `nexus-` convention as `nexus-sidebar-collapsed` / `nexus-dark-mode`).

### Coverage & adding a language

Every page (Dashboard, Knowledge Base, Sources, Projects, Analytics, Admin, Profile, Settings, Invite, onboarding) and shared component is translated, including dynamic strings (relative timestamps, status labels, validation messages, toasts). Two developer-only reference blocks in Settings → LLM Providers — the OpenAI-compatible callout and the generated `config.yaml` preview — are intentionally left in English.

To add a locale: create `src/lib/locales/<code>.ts` exporting the same keys, then register it in the `LOCALES` array and `DICTS` map in `i18n.tsx` (endonym, English name, `dir`, flag emoji). Any key it omits falls back to English automatically.

---
