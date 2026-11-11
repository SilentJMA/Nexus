# 11. Development

## Run it

```bash
./setup.sh --local --start     # first time, and whenever dependencies change
./dev.sh                       # afterwards: backend :8000 + frontend :3000, hot reload
```

`./setup.sh doctor` checks the toolchain. The same tasks exist as dependency-free npm scripts
for any platform — `npm run setup`, `npm run dev`, `npm run dev:backend`, `npm run dev:frontend`
(see `scripts/nexus.mjs`). The database schema needs no attention: the backend
updates it on start.

## Layout

```
backend/
  app/
    api/            routes (thin), auth, rate limits, security headers, schemas
    repositories/   SQL + rules per aggregate; raise DomainError
    search/         retrieval pipeline
    query/          orchestrator: search → synthesis → events
    evals/          scoring, judge, eval service
    guardrails.py   question / evidence / answer checks
    connectors/     one module per source, plus validate.py
    providers/      one module per LLM provider, plus registry
    sync/           scheduler
    graph/          optional knowledge graph
    secrets/        credential encryption
    observability/  metrics, JSON logs
    schema_sync.py  brings the database up to date at startup
    config.py       typed settings
  alembic/versions/ ordered schema revisions (applied automatically)
  tests/
frontend/src/       app/ (pages), components/, lib/ (api.ts, i18n)
docker/             backup, caddy, observability, postgres
setup.sh  setup.ps1  dev.sh  Nexus.command  Nexus.bat
```

## Conventions

```mermaid
flowchart LR
    R[Route] -->|one call| M[Deep module: repository / orchestrator / service]
    M -->|raises| E[DomainError] -->|mapped once| H[HTTP status]
    M -->|flush| DB[(DB)]
    R -->|commit| DB
```

- **Routes stay thin.** Logic goes in a module with a small interface; that interface is what
  tests call.
- **Repositories flush, routes commit.** Rules raise `DomainError` subclasses, never HTTP errors.
- **Read side effects after the commit boundary carefully.** Pass ids, not ORM rows, to
  background work.
- **Secrets never enter the repository.** Keys live in `.env` or, for sources, encrypted in the
  database.
- **Frontend:** every backend call goes through `lib/api.ts`; every visible string through `t()`.

## Tests

```bash
make test-unit     # the tests that need no database
make test          # everything, against a throwaway PostgreSQL started with Docker
```

| Kind | Files | Needs |
|---|---|---|
| Pure logic | `test_guardrails`, `test_evals`, `test_retry`, `test_cost_caps`, `test_rate_limit_tiers`, `test_secret_vault`, `test_schema_sync`, … | nothing |
| Connector contracts | `test_connector_contracts` — vendor APIs faked with `httpx.MockTransport` | nothing |
| Static | `test_static_checks` — no undefined names anywhere in `app/`; the app constructs with a session secret set | nothing |
| Repositories and end-to-end | `test_*_repository`, `test_e2e`, `test_access_control` — marked `db` | a disposable database |

### The database tests delete rows

They truncate `users`, `projects` and `data_sources` and everything that references them. Two
things keep that away from real data:

- The suite reads **`TEST_DATABASE_URL`**, never `DATABASE_URL`, so a development `.env` cannot aim
  it at your working database.
- It **refuses to start** unless the database name ends in `_test`. `TEST_ALLOW_DESTRUCTIVE=1`
  overrides the check for a database that is disposable under another name.

Without Docker, create the database yourself and point the suite at it:

```bash
createdb nexus_test
psql -d nexus_test -c 'CREATE EXTENSION vector; CREATE EXTENSION pg_trgm;'
cd backend
TEST_DATABASE_URL=postgresql+asyncpg://<user>:<password>@localhost:5432/nexus_test \
  .venv/bin/python -m pytest tests -q
```

The fixtures create the schema. Select or skip the database tests with `-m db` / `-m "not db"`.

### Continuous integration

`.github/workflows/ci.yml` runs on every pull request and on `main`:

```mermaid
flowchart LR
    PR[Pull request or push to main] --> B[Backend tests<br/>PostgreSQL 17 + pgvector service]
    PR --> F[Frontend<br/>tsc and next build]
    PR --> D[Docs<br/>every Mermaid block parses]
    B --> OK{All green?}
    F --> OK
    D --> OK
    OK -->|no| X[Merge blocked]
    OK -->|yes| M[Mergeable]
```

Check the diagrams locally with `npm install --no-save mermaid jsdom && node scripts/check_mermaid.mjs`.

Frontend: `cd frontend && npx tsc --noEmit`.

Load: `make load-test` (k6; 300 virtual users).

## Verify by running it

Tests that never start the app once let through a handler that referenced a name it had not
imported, a security policy that blocked the UI from its own API, and a dependency missing from
the requirements. Each was invisible to unit tests and obvious within a minute of using the app.
So before calling a change to the query path, the installer or the frontend–backend seam done:

1. start it (`./setup.sh --local --start`),
2. create an admin on a fresh database,
3. ask a question and watch it stream,
4. open **Quality**.

## Changing the schema

```mermaid
flowchart LR
    A[Edit models/schema.py] --> B["make schema-revision name='add x'"]
    B --> C[Review the generated file in alembic/versions]
    C --> D[Restart the backend — it applies the revision]
    D --> E[Commit model + revision together]
```

Revisions must be additive or carry their data forward: they run unattended on other people's
databases at startup. A revision that needs something from the environment (as credential
encryption needs `ENCRYPTION_KEY`) must degrade with a warning rather than fail startup.

## Adding things

| To add | Start at |
|---|---|
| a source type | [6. Connectors → Writing a connector](06_connectors.md#writing-a-connector) |
| an LLM provider | [5. LLM providers → Adding a provider](05_providers.md#adding-a-provider) |
| a retriever | a method on `SearchPipeline`, registered in `search()` and the planner |
| a guardrail rule | a pattern in `guardrails.py`, a test in `test_guardrails.py`, a label in the locale files |
| an API endpoint | a thin route calling a repository or service; a typed function in `lib/api.ts` |
| a language | a file in `frontend/src/lib/locales/`, registered in `i18n.tsx` |

## Not built yet

- Nonce-based content-security policy (the current one allows inline scripts and styles)
- UI for per-user limit overrides and an admin cost widget (the API exists)
- A form for Notion sources; editing an integration's credentials in place
- Guardrail and evaluation settings in the UI (they are in `config.yaml`)
- Streaming replication and a multi-node deployment guide
