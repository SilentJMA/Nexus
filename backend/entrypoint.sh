#!/bin/sh
# Container entrypoint: sync the schema, bootstrap the first admin, then start.
# Safe to run on every boot -- each step is idempotent.
set -e

# The app brings the database schema up to date by itself on startup. It is
# done once here as well, because first-run bootstrap needs the tables.
export CK_DATABASE_URL="${CK_DATABASE_URL:-$DATABASE_URL}"
python -m app.schema_sync

echo "[entrypoint] Checking for first-run bootstrap..."
python -m scripts.bootstrap

echo "[entrypoint] Starting API server on 0.0.0.0:${BACKEND_PORT:-8000} (workers: ${UVICORN_WORKERS:-4})..."
exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port "${BACKEND_PORT:-8000}" \
  --workers "${UVICORN_WORKERS:-4}" \
  --limit-concurrency "${UVICORN_LIMIT_CONCURRENCY:-500}" \
  --timeout-keep-alive 30
