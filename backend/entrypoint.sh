#!/bin/sh
# Container entrypoint: apply database migrations, then start the API server.
# Safe to run on every boot -- `alembic upgrade head` is a no-op when the
# schema is already current, so restarts and rolling deploys stay idempotent.
set -e

# Alembic reads the connection string from CK_DATABASE_URL (see alembic/env.py).
# In the container the app is configured through DATABASE_URL, so mirror it here
# unless CK_DATABASE_URL was set explicitly.
export CK_DATABASE_URL="${CK_DATABASE_URL:-$DATABASE_URL}"

echo "[entrypoint] Applying database migrations (alembic upgrade head)..."
alembic upgrade head

echo "[entrypoint] Starting API server on 0.0.0.0:${BACKEND_PORT:-8000}..."
exec uvicorn app.main:app --host 0.0.0.0 --port "${BACKEND_PORT:-8000}"
