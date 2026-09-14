# Wiki Documentation Summary

Generated: 2026-09-01 09:52:43
Manually updated: 2026-09-04 — query-path caching layer (`app/cache.py`, `synthesis_prompt.py`), context shaping, opt-in answer cache, provider token accounting, the redesigned Profile page, and the reworked Settings page (context-shaping + answer-cache controls, editable via `/api/settings`).
Manually updated: 2026-09-04 — full UI internationalization (`src/lib/i18n.tsx` + `src/lib/locales/{en,fr,es,de,ar}.ts`): English, French, Spanish, German, Arabic; per-browser locale (`nexus-locale`), RTL for Arabic, language selector in Settings → Language and the header menu. See the Internationalization section in `08_frontend.md`.
Manually updated: 2026-09-14 — Phase 2 completion:
  - **Graph-augmented retrieval** (`app/graph/*`, migration 009). Entity/relation extraction during sync, bi-temporal supersession, `_graph_search` retriever with 1-2 hop traversal, NetworkX community detection with LLM summaries, RRF fusion integration, and A/B eval via `python -m eval.runner --compare-graph`. Feature-flagged via `graph.enabled`. See `04_search-pipeline.md` (Graph retriever) and `03_database.md` (Migration 009).
  - **Three new connectors** dispatched under `source_type=custom` via `config.provider`: `GoogleDriveConnector` (service-account JWT, folder traversal, Docs/Sheets/Slides export), `JiraConnector` (REST v3, issues + comments with ADF flattening), `LinearConnector` (GraphQL, issues + comments). See `06_connectors.md`.
Repository: DieKG
Commit: `482d70b3cd2cbec00e1ac5ea87cfa3d15141e129`

## Generation Status

**Overall Status**: ✅ Complete

| Metric | Expected | Actual | Status |
|--------|----------|--------|--------|
| Pages | 10 | 10 | ✅ |
| Sections | 38 | 38 | ✅ |
| Citations | - | 200 | ✅ |
| Diagrams | 12 | 12 valid | ✅ |

## Page Details

| Page | Title | Sections | Citations | Diagrams | Status |
|------|-------|----------|-----------|----------|--------|
| 01_overview.md | Project Overview | 4/4 | 43 | 1 | ✅ |
| 02_architecture.md | System Architecture | 4/4 | 29 | 3 | ✅ |
| 03_database.md | Database Schema | 4/4 | 27 | 1 | ✅ |
| 04_search-pipeline.md | Search Pipeline | 5/5 | 9 | 2 | ✅ |
| 05_providers.md | LLM Provider System | 3/3 | 22 | 1 | ✅ |
| 06_connectors.md | Data Connectors | 3/3 | 17 | 1 | ✅ |
| 07_api.md | API Reference | 3/3 | 16 | 1 | ✅ |
| 08_frontend.md | Frontend Architecture | 4/4 | 0 | 1 | ✅ |
| 09_configuration.md | Configuration and Deployment | 4/4 | 16 | 1 | ✅ |
| 10_development.md | Development Guide | 4/4 | 21 | 0 | ✅ |

## Source Coverage

### Covered Files

- `Makefile` - cited in 01_overview.md, 09_configuration.md, 10_development.md
- `README.md` - cited in 01_overview.md
- `backend/alembic/versions/001_initial_schema.py` - cited in 02_architecture.md, 03_database.md
- `backend/app/api/auth.py` - cited in 02_architecture.md, 07_api.md
- `backend/app/api/routes.py` - cited in 02_architecture.md, 04_search-pipeline.md, 07_api.md
- `backend/app/config.py` - cited in 02_architecture.md, 09_configuration.md
- `backend/app/connectors/base.py` - cited in 02_architecture.md, 05_providers.md, 06_connectors.md
- `backend/app/main.py` - cited in 02_architecture.md
- `backend/app/models/schema.py` - cited in 02_architecture.md, 03_database.md, 06_connectors.md
- `backend/app/providers/anthropic.py` - cited in 05_providers.md
- `backend/app/providers/base.py` - cited in 02_architecture.md, 05_providers.md, 06_connectors.md
- `backend/app/providers/ollama.py` - cited in 05_providers.md
- `backend/app/providers/openai_provider.py` - cited in 05_providers.md
- `backend/app/providers/registry.py` - cited in 02_architecture.md, 05_providers.md
- `config.example.yaml` - cited in 01_overview.md, 09_configuration.md
- `docker-compose.yml` - cited in 01_overview.md, 02_architecture.md, 09_configuration.md
- `docker/postgres/init.sql` - cited in 03_database.md
- `frontend/package.json` - cited in 10_development.md
- `package.json` - cited in 10_development.md

### Uncovered Files

> Files listed in TOC but not cited in any documentation:

- `.env.example`
- `backend/app/search/pipeline.py`
- `backend/pyproject.toml`
- `backend/requirements.txt`
- `frontend/src/app/globals.css`
- `frontend/src/app/layout.tsx`
- `frontend/src/app/page.tsx`
- `frontend/src/app/profile/page.tsx`
- `frontend/src/app/projects/page.tsx`
- `frontend/src/app/query/page.tsx`
- `frontend/src/app/settings/page.tsx`
- `frontend/src/app/sources/page.tsx`
- `frontend/src/components/AnswerPanel.tsx`
- `frontend/src/components/CitationPanel.tsx`
- `frontend/src/components/Header.tsx`
- `frontend/src/components/ProjectSelector.tsx`
- `frontend/src/components/SearchBar.tsx`
- `frontend/src/components/Sidebar.tsx`
- `frontend/src/components/SourcesTable.tsx`
- `frontend/src/components/StatsCard.tsx`
- `frontend/src/lib/api.ts`

## Issues

### Errors

None

### Recommendations

- Add citations for 21 uncovered source files
- Improve citation coverage in 1 pages with fewer than 3 citations
