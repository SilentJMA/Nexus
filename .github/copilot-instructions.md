# GitHub Copilot Instructions — DieKG

You are working on DieKG (DieKnowledgeBase), a self-hosted enterprise knowledge base with hybrid search, pluggable LLM providers, and multi-source ingestion.

## Quick Reference

Read `AGENTS.md` at the repo root for full project context, architecture, and conventions.
Read `docs/wiki/` for detailed documentation on each subsystem (10 pages covering architecture, database, search pipeline, providers, connectors, API, frontend, configuration, deployment, and development).

## Stack

- **Backend**: Python 3.12, FastAPI, SQLAlchemy 2.0 (async), Alembic, httpx
- **Frontend**: Next.js 15 (App Router), React 19, TypeScript, Tailwind CSS v4
- **Database**: PostgreSQL 17 with pgvector (HNSW indexes) and pg_trgm
- **Cache**: Redis 7

## Critical Conventions

### Backend
- All code is async — use `async/await` for DB queries and HTTP calls
- SQLAlchemy 2.0 `select()` style — never legacy `session.query()`
- Provider file naming: `openai_provider.py` (not `openai.py`, avoids stdlib conflict)
- Config loaded from `config.yaml` with `${VAR:-default}` env var substitution
- Auth: `DK-API-Key` header (SHA-256 hashed) or `Authorization: Bearer` (OIDC)

### Frontend
- Source status type: `"healthy" | "warning" | "error"` — never `"ok"` or `"syncing"`
- Document count field: `documentCount` — never `embeddings`
- Mock data defined in `@/lib/api` — don't duplicate in page files
- CSS variables in `globals.css`, Tailwind tokens via `@theme inline`
- Form inputs use `.form-input` CSS class
- localStorage keys prefixed with `diekg-`
- Wrap `useSearchParams()` in `<Suspense>` boundaries
- Dark mode: `.dark` class on `<html>`, toggled via Sidebar component

### Database
- UUID primary keys with `gen_random_uuid()` defaults
- 4 separate embedding tables (slack, code, wiki, custom) unified via VIEW
- HNSW indexes for vector search, GIN indexes for JSONB metadata
