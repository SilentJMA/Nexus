.PHONY: quickstart local seed up down build logs db-shell migrate backend frontend dev lint test clean load-test

# One command from a fresh clone to a running, migrated, healthy stack.
quickstart:
	./setup.sh

# Apple-Silicon-friendly local mode: Postgres+Redis in Docker, backend/frontend
# native, all LLMs served by a local Ollama. Runs the same script with --local,
# which also pulls the recommended models the first time.
local:
	./setup.sh --local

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

# Migrations run automatically when the backend container boots (see
# backend/entrypoint.sh). This target is for local, non-Docker development.
migrate:
	cd backend && PYTHONPATH=$$(pwd) alembic upgrade head

migrate-new:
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

clean:
	docker compose down -v
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .next -exec rm -rf {} + 2>/dev/null || true

# Load test — 300 concurrent VUs, 5-min hold, 50-QPS bursts.
# Requires k6 (brew install k6). See backend/tests/load/README.md for env vars.
load-test:
	node backend/tests/load/prepare_queries.js
	k6 run backend/tests/load/run.js
