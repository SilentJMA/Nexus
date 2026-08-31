# Frontend Architecture

## Overview

The frontend is a Next.js 15 application using the App Router, React 19, TypeScript, and Tailwind CSS v4 with the Metronic KTUI design system.

```
frontend/
├── src/
│   ├── app/                    # Next.js App Router pages
│   │   ├── layout.tsx          # Root layout (sidebar + header shell)
│   │   ├── globals.css         # CSS variables, Tailwind theme, form-input class
│   │   ├── page.tsx            # Dashboard (/)
│   │   ├── query/page.tsx      # Knowledge Base search (/query)
│   │   ├── sources/page.tsx    # Data sources table (/sources)
│   │   ├── projects/page.tsx   # Project cards (/projects)
│   │   ├── settings/page.tsx   # Settings tabs (/settings)
│   │   └── profile/page.tsx    # Profile tabs (/profile)
│   ├── components/             # Shared React components
│   │   ├── Sidebar.tsx         # Collapsible navigation sidebar
│   │   ├── Header.tsx          # Fixed top bar with search + user menu
│   │   ├── StatsCard.tsx       # Dashboard metric card
│   │   ├── SourcesTable.tsx    # Data source table component
│   │   ├── SearchBar.tsx       # Query input bar
│   │   ├── AnswerPanel.tsx     # Streaming answer renderer
│   │   ├── CitationPanel.tsx   # Evidence/citation display
│   │   └── ProjectSelector.tsx # Project context dropdown
│   └── lib/
│       └── api.ts              # Type definitions, mock data, API functions
├── public/                     # Static assets
├── package.json                # Dependencies (Next.js 15, React 19, Tailwind v4)
├── tsconfig.json               # TypeScript configuration
├── next.config.ts              # Next.js configuration
└── tailwind.config.ts          # Tailwind configuration
```

## Pages

### Dashboard (`/`)

The landing page showing system overview:
- 4 `StatsCard` components (total documents, sources, projects, queries)
- Recent queries list with timestamps
- Source health summary with status indicators

### Knowledge Base (`/query`)

The main search interface:
- `SearchBar` component with full-width input
- `AnswerPanel` for streaming AI-synthesized answers (token-by-token via SSE)
- `CitationPanel` showing source evidence with links

### Data Sources (`/sources`)

Tabular view of all connected sources:
- `SourcesTable` with type badges (slack/code/wiki/custom), status dots (healthy/warning/error), document counts
- Sync schedule and last sync time display

### Projects (`/projects`)

Card grid of knowledge projects:
- Each card shows project name, description, member count, source count
- Created-by attribution and timestamp

### Settings (`/settings`)

5-tab settings interface:

| Tab | Contents |
|-----|----------|
| General | Instance name/URL, default project, data retention periods |
| LLM Providers | Provider routing (embed/distill/rerank/synthesize), API keys, Ollama URL |
| Search | RRF K parameter, rerank top N, max results, 6 retriever weight sliders, age decay |
| Authentication | OIDC config (provider/client ID/secret), API key management toggles |
| Notifications | Sync failure alerts, stale source warnings, usage report toggles |

All settings use the `.form-input` CSS class. Sticky "Save Changes" button with success animation.

### Profile (`/profile`)

3-tab profile page with `?tab=` deep-link support (via `useSearchParams` + `Suspense` boundary):

| Tab | Contents |
|-----|----------|
| Profile | Avatar (initials), personal info form, timezone, preferences |
| API Keys | Data table with masked key prefixes, project scope, create/revoke |
| Activity | Color-coded action feed with icons per action type |

## Components

### Sidebar (`Sidebar.tsx`)

- Collapses from 280px → 80px width
- Hover-expand when collapsed (desktop only)
- Persists state in `localStorage` key `diekg-sidebar-collapsed`
- Dark mode toggle (persists to `diekg-dark-mode`, toggles `.dark` class on `<html>`)
- Navigation links with active state highlighting via `usePathname()`

### Header (`Header.tsx`)

- Fixed position top bar
- Embedded `SearchBar` for quick queries
- `ProjectSelector` dropdown for context switching
- Notification bell (count badge)
- User dropdown menu with links to Profile page and API Keys tab
- Uses `useRouter()` for programmatic navigation

## Type System (`lib/api.ts`)

### Source

```typescript
interface Source {
  id: string;
  name: string;
  type: "slack" | "code" | "wiki" | "custom";
  status: "healthy" | "warning" | "error";  // NOT "ok" or "syncing"
  documentCount: number;                      // NOT "embeddings"
  lastSync: string;
  syncSchedule: string;
}
```

### Project

```typescript
interface Project {
  id: string;
  name: string;
  description: string;
  memberCount: number;
  sourceCount: number;
  createdAt: string;
  createdBy: string;
}
```

### Mock Data

All pages currently use mock data defined in `lib/api.ts`:
- `MOCK_SOURCES` — 4 example sources
- `MOCK_PROJECTS` — 3 example projects
- `MOCK_RECENT_QUERIES` — 5 example queries
- `MOCK_STATS` — 4 dashboard stats

The only live API call is `queryKnowledgeBase()` which connects to the SSE streaming endpoint.

## Styling

### CSS Variables

Defined in `globals.css` on `:root` (light) and `.dark` (dark mode):

```css
--background, --foreground         /* Page background and text */
--card, --card-foreground          /* Card surfaces */
--primary, --primary-foreground    /* Brand/accent color */
--muted, --muted-foreground        /* Subdued backgrounds */
--border                           /* Border color */
--radius                           /* Border radius token */
```

### Tailwind Integration

CSS variables are mapped to Tailwind tokens via `@theme inline` in `globals.css`, enabling both `bg-[var(--card)]` and semantic class usage.

### Custom Sizes

- `text-2sm` → 0.8125rem (13px) — used for form labels and secondary text
- `text-2xs` → 0.6875rem (11px) — used for badges and timestamps

### Form Input Class

The `.form-input` class in `globals.css` provides consistent form styling:
- Full width, 2.5rem height, rounded corners
- Card background, border from `--border` variable
- Focus state: primary-colored border + box-shadow ring
- Transition on border and shadow for smooth interaction

### Dark Mode

Toggled via `.dark` class on the `<html>` element. The Sidebar component manages this:
1. On mount: read `diekg-dark-mode` from localStorage
2. On toggle: update localStorage + toggle `.dark` class on `document.documentElement`
