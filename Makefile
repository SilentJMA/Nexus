.PHONY: restore-drill test test-unit quickstart local docker prod doctor status update stop seed up down build logs db-shell schema-revision backend frontend dev lint test clean load-test backup restore

# One command from a fresh clone to a running stack. Asks which mode the
# first time, then remembers it (NEXUS_MODE in .env).
quickstart:
	./setup.sh

# Laptop mode: backend + frontend native with hot reload, then start the app.
# Uses Docker for Postgres/Redis if it is running, native Postgres otherwise.
local:
	./setup.sh --local --start

# Everything in containers, on localhost.
docker:
	./setup.sh --docker

# Production: Caddy TLS on 80/443, database not exposed.
# Usage: make prod HOSTNAME=kb.example.com [BACKUPS=1] [OBSERVABILITY=1]
prod:
	@test -n "$(HOSTNAME)" || (echo "usage: make prod HOSTNAME=<fqdn> [BACKUPS=1] [OBSERVABILITY=1]"; exit 2)
	./setup.sh --prod --hostname $(HOSTNAME) $(if $(BACKUPS),--with-backups) $(if $(OBSERVABILITY),--with-observability)

# Check this machine and install without changing anything.
doctor:
	./setup.sh doctor

status:
	./setup.sh status

# Pull the latest code, rebuild, migrate — in whatever mode this install uses.
update:
	./setup.sh update

stop:
	./setup.sh stop

# Load showcase demo data into the running stack (sources, projects, docs, analytics).
seed:
	docker compose exec -T backend python -m scripts.seed_showcase_data

up:
	docker compose up -d

down:
	docker compose down

build:
	docker compose build

logs:
	docker compose logs -f

logs-backend:
	docker compose logs -f backend

logs-frontend:
	docker compose logs -f frontend

db-shell:
	docker compose exec postgres psql -U $${POSTGRES_USER:-ck_user} -d $${POSTGRES_DB:-nexus}

# There is no migrate target: the app brings the database schema up to date
# itself on startup (backend/app/schema_sync.py). This one is for contributors
# adding a schema change.
schema-revision:
	cd backend && PYTHONPATH=$$(pwd) alembic revision --autogenerate -m "$(name)"

backend-dev:
	cd backend && PYTHONPATH=$$(pwd) uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

frontend-dev:
	cd frontend && npm run dev

dev:
	./dev.sh

# Local (non-Docker) dev setup: install deps and scaffold config files.
# For a full containerised stack, prefer `make quickstart`.
setup:
	cp -n .env.example .env || true
	cp -n config.example.yaml config.yaml || true
	cd frontend && npm install
	cd backend && pip install -r requirements.txt
	@echo "Setup complete. Edit .env and config.yaml, then run 'make up' (or 'make dev')"

# Full suite against a throwaway Postgres (needs Docker). The database tests
# delete rows, so they only ever run against a database named *_test.
TEST_PG_PORT ?= 55432
TEST_COMPOSE = docker compose -f docker/test-compose.yml
test:
	TEST_POSTGRES_PORT=$(TEST_PG_PORT) $(TEST_COMPOSE) up -d --wait
	cd backend && TEST_DATABASE_URL=postgresql+asyncpg://nexus_test:nexus_test@localhost:$(TEST_PG_PORT)/nexus_test \
		python -m pytest tests -q; status=$$?; \
		cd .. && $(TEST_COMPOSE) down -v; exit $$status

# The tests that need no database.
test-unit:
	cd backend && python -m pytest tests -q -m "not db"

clean:
	docker compose down -v
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .next -exec rm -rf {} + 2>/dev/null || true

# Load test — 300 concurrent VUs, 5-min hold, 50-QPS bursts.
# Requires k6 (brew install k6). See backend/tests/load/README.md for env vars.
load-test:
	node backend/tests/load/prepare_queries.js
	k6 run backend/tests/load/run.js

# Run a one-off backup now (uses the same script as the scheduled cron).
# Requires: `docker compose --profile backup build` at least once.
backup:
	docker compose --profile backup run --rm backup backup

# Restore from a backup file in the nexus_backups volume.
# Usage: make restore FROM=nexus-2026-09-15T03-00-00Z.dump
restore:
	@test -n "$(FROM)" || (echo "usage: make restore FROM=<file>"; exit 2)
	docker compose --profile backup run --rm backup restore $(FROM)
	docker compose run --rm backend python -m app.schema_sync
	docker compose run --rm backend python -m scripts.reapply_erasures --from-file /backups/erasures.jsonl
	docker compose run --rm backend python -m scripts.verify_audit_chain

# Prove the newest backup restores: into a scratch database, with erasures
# re-applied, the audit chain verified and row counts compared. Prints PASS or
# FAIL; never touches the live database. Run it every quarter.
DRILL_DB ?= nexus_restore_drill
restore-drill:
	@set -e; \
	dump=$$(docker compose --profile backup run --rm -e DRILL_DB=$(DRILL_DB) backup drill-restore | tail -n 1 | tr -d '\r'); \
	stamp=$${dump%%.dump*}; \
	status=0; \
	docker compose run --rm backend sh -c 'python -m scripts.restore_drill --skip-restore \
	  --database-url "$${DATABASE_URL%/*}/$(DRILL_DB)" \
	  --manifest "/backups/'"$$stamp"'.manifest.json" --erasures /backups/erasures.jsonl' || status=$$?; \
	docker compose --profile backup run --rm -e DRILL_DB=$(DRILL_DB) backup drill-drop >/dev/null; \
	exit $$status
