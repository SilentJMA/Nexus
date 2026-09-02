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
| `/` | `page.tsx` | **Dashboard** — 4 stats cards (documents, sources, queries, response time), recent queries list, source health overview |
| `/query` | `query/page.tsx` | **Knowledge Base** — Chat interface with conversation history, SSE streaming answers with inline markdown, status indicators (planning/searching/synthesizing), citation side panel |
| `/sources` | `sources/page.tsx` | **Data Sources** — Metronic-style table with sortable headers, search/filter bar, checkbox selection, 3-dot action menus, pill status badges. Add Source modal with project assignment and file upload dropzone |
| `/projects` | `projects/page.tsx` | **Projects** — Card grid showing project name, description, member count, source count with create/edit modals |
| `/analytics` | `analytics/page.tsx` | **Analytics** — Query volume, response times, and source usage metrics |
| `/settings` | `settings/page.tsx` | **Settings** — 5 tabs: General, LLM Providers, Search, Auth, Notifications |
| `/profile` | `profile/page.tsx` | **Profile** — 3 tabs: Personal Info, API Keys, Activity. Supports `?tab=api-keys` deep linking |

### Layout Structure

The root layout (`layout.tsx`) wraps all pages with:
- `Sidebar` component (left navigation, collapsible)
- `Header` component (top bar with search, project selector, user menu)
- Main content area with responsive padding

Dark mode is toggled via a class on `<html>` and persisted to `localStorage` with the key `diekg-dark-mode`.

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
| **ProjectSelector** | `projects`, `activeProject` | Dropdown in the header to switch the active project context. Filters all data views |

Sources: [Sidebar.tsx](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/src/components/Sidebar.tsx), [Header.tsx](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/src/components/Header.tsx)
<!-- END:AUTOGEN diekg_08_frontend_components -->

---

<!-- BEGIN:AUTOGEN diekg_08_frontend_type-system -->
## Type System and API

### Core Types (`frontend/src/lib/api.ts`)

| Type | Key Fields | Notes |
|------|-----------|-------|
| `Source` | `id`, `name`, `source_type`, `status`, `documentCount`, `lastSync` | `status` is `"healthy" \| "warning" \| "error"` (never `"ok"`). Uses `documentCount` (not `embeddings`) |
| `Project` | `id`, `name`, `description`, `memberCount`, `sourceCount` | |
| `RecentQuery` | `id`, `query`, `timestamp`, `resultCount` | |
| `DashboardStats` | `totalDocuments`, `activeSources`, `queriesThisWeek`, `avgResponseTime` | |

### Mock Data

During development, the frontend uses mock data constants defined in `api.ts`:

| Constant | Type | Description |
|----------|------|-------------|
| `MOCK_SOURCES` | `Source[]` | 4 sample sources (Slack, GitHub, Confluence, Notion) |
| `MOCK_PROJECTS` | `Project[]` | 3 sample projects |
| `MOCK_RECENT_QUERIES` | `RecentQuery[]` | 5 sample recent queries |
| `MOCK_STATS` | `DashboardStats` | Dashboard metric values |

### API Functions

| Function | Return Type | Description |
|----------|------------|-------------|
| `fetchSources()` | `Promise<Source[]>` | Lists all data sources |
| `createSource(body)` | `Promise<Source>` | Creates a new data source |
| `fetchProjects()` | `Promise<Project[]>` | Lists all projects |
| `addSourceToProject(projectId, sourceId)` | `Promise<void>` | Links a source to a project |
| `queryKnowledgeBase(query, projectId)` | `ReadableStream<Uint8Array>` | Opens SSE connection to `/api/query` |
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
| `diekg-sidebar-collapsed` | Sidebar collapse state (boolean) |
| `diekg-dark-mode` | Dark mode preference (boolean) |

Sources: [globals.css](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/src/app/globals.css)
<!-- END:AUTOGEN diekg_08_frontend_styling -->

---
