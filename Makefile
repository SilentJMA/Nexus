.PHONY: up down build logs db-shell migrate backend frontend dev lint test clean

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
	docker compose exec postgres psql -U $${POSTGRES_USER:-ck_user} -d $${POSTGRES_DB:-cerebras_knowledge}

migrate:
	cd backend && alembic upgrade head

migrate-new:
	cd backend && alembic revision --autogenerate -m "$(name)"

backend-dev:
	cd backend && uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

frontend-dev:
	cd frontend && npm run dev

dev:
	./dev.sh

setup:
	cp -n .env.example .env || true
	cp -n config.example.yaml config.yaml || true
	cd frontend && npm install
	cd backend && pip install -r requirements.txt
	@echo "Setup complete. Edit .env and config.yaml, then run 'make up'"

clean:
	docker compose down -v
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .next -exec rm -rf {} + 2>/dev/null || true
