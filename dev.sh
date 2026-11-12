#!/usr/bin/env bash
# Run the Nexus backend and frontend together for local development.
#   Backend : FastAPI/uvicorn on :8000 (uses backend/.venv if present)
#   Frontend: Next.js dev server on :3000
# Ctrl+C stops BOTH, including the uvicorn reloader and the Next child.
# Requires a running Postgres (see `make up`, `./setup.sh --local`, or a local
# instance).
set -uo pipefail

# The frontend build tool sends no usage data.
export NEXT_TELEMETRY_DISABLED=1
cd "$(dirname "$0")"

# Load .env so DATABASE_URL / SESSION_SECRET / ENCRYPTION_KEY reach the app
# without needing a shell export. Existing env vars still win.
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

# Point the backend at the repo-root config.yaml so it doesn't fall back to
# defaults when started from a subshell.
# A relative DK_CONFIG_PATH (e.g. "./config.yaml" in .env) is relative to this
# folder, but the backend runs from backend/ — where it would not be found,
# and the app would silently start with built-in defaults. Make it absolute.
DK_CONFIG_PATH="${DK_CONFIG_PATH:-$(pwd)/config.yaml}"
case "$DK_CONFIG_PATH" in /*) ;; *) DK_CONFIG_PATH="$(pwd)/${DK_CONFIG_PATH#./}" ;; esac
export DK_CONFIG_PATH
if [ ! -f "$DK_CONFIG_PATH" ]; then
  echo "[dev] config file not found: $DK_CONFIG_PATH — run ./setup.sh --local first" >&2
  exit 1
fi

BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-3000}"

# The UI calls /api/* on its own origin; Next.js forwards those to the backend.
export BACKEND_INTERNAL_URL="${BACKEND_INTERNAL_URL:-http://localhost:${BACKEND_PORT}}"

if [ ! -x backend/.venv/bin/uvicorn ] || [ ! -d frontend/node_modules ]; then
  echo "[dev] Dependencies are not installed yet. Run:  ./setup.sh --local" >&2
  exit 1
fi

if [ -x "backend/.venv/bin/uvicorn" ]; then
  UVICORN=".venv/bin/uvicorn"   # resolved from inside backend/
elif [ -x "backend/.venv/Scripts/uvicorn.exe" ]; then
  UVICORN=".venv/Scripts/uvicorn.exe"   # Windows venv layout
else
  UVICORN="uvicorn"
fi

prefix() { sed -u "s/^/[$1] /" 2>/dev/null || sed "s/^/[$1] /"; }

# Recursively terminate a process and all of its descendants.
kill_tree() {
  local pid=$1 child
  # Git Bash on Windows has no pgrep, and uvicorn's reloader/workers are native
  # Windows processes; let taskkill walk the real process tree instead.
  if [ -r "/proc/$pid/winpid" ] && command -v taskkill >/dev/null 2>&1; then
    taskkill //F //T //PID "$(cat "/proc/$pid/winpid")" >/dev/null 2>&1 || true
    return
  fi
  for child in $(pgrep -P "$pid" 2>/dev/null); do kill_tree "$child"; done
  kill -TERM "$pid" 2>/dev/null || true
}

pids=()
# Each service writes its own PID before exec'ing. $! is not reliable here:
# with `> >(prefix ...)` some bash builds (Git Bash) report the log-prefixer's
# PID, so Ctrl+C would kill the prefixer and orphan the server.
piddir="$(mktemp -d)"
cleanup() {
  trap '' INT TERM
  echo ""
  echo "[dev] shutting down both services..."
  for f in "$piddir"/*.pid; do [ -f "$f" ] && kill_tree "$(cat "$f")"; done
  for pid in "${pids[@]}"; do kill_tree "$pid"; done
  rm -rf "$piddir"
  wait 2>/dev/null || true
  exit 0
}
trap cleanup INT TERM

echo "[dev] backend  -> http://localhost:${BACKEND_PORT}"
echo "[dev] frontend -> http://localhost:${FRONTEND_PORT}"
echo "[dev] press Ctrl+C to stop both"

# Writes its own PID to the file named first, then becomes the command: the
# PID recorded is the server's. (Not $BASHPID: macOS ships bash 3.2, which
# does not have it.)
record_pid='echo $$ > "$0"; exec "$@"'

# Process substitution keeps $! pointing at the real service subshell,
# so kill_tree can reach uvicorn/npm and their children.
( cd backend && export PYTHONPATH="${PWD}:${PYTHONPATH:-}" && exec sh -c "$record_pid" "$piddir/backend.pid" "${UVICORN}" app.main:app --reload --host 0.0.0.0 --port "${BACKEND_PORT}" ) > >(prefix "backend") 2>&1 &
pids+=($!)

( cd frontend && exec sh -c "$record_pid" "$piddir/frontend.pid" npm run dev -- --port "${FRONTEND_PORT}" ) > >(prefix "frontend") 2>&1 &
pids+=($!)

wait
