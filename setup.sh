#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# Nexus one-command setup.
#
# Brings a fresh clone from zero to a running stack. Idempotent and
# non-interactive by design, so a human or an agent can run it unattended:
#
#   ./setup.sh                 # containerised stack (Postgres, Redis, backend, frontend)
#   ./setup.sh --local         # Apple-Silicon-friendly mode: Postgres+Redis in Docker,
#                              # backend/frontend run natively, all LLMs via local Ollama
#   ./setup.sh --prod --hostname kb.example.com
#                              # production install: Caddy TLS on 80/443, un-published DB
#                              # ports, JSON logs, cost caps + rate limits + backups all
#                              # switched on. Requires cloud LLM provider keys in .env.
#   ./setup.sh --seed          # ...and load showcase demo data
#   ./setup.sh --no-build      # start without rebuilding images (ignored with --local)
#   ./setup.sh --help
#
# Re-running is safe: existing config and secrets are preserved, and
# `docker compose up` / migrations are no-ops when already current.
# ---------------------------------------------------------------------------
set -euo pipefail
cd "$(dirname "$0")"

SEED=0
BUILD=1
LOCAL=0
PROD=0
HOSTNAME_ARG=""

while [ $# -gt 0 ]; do
  case "$1" in
    --seed) SEED=1 ;;
    --no-build) BUILD=0 ;;
    --local) LOCAL=1 ;;
    --prod) PROD=1 ;;
    --hostname)
      shift
      HOSTNAME_ARG="${1:-}"
      ;;
    --hostname=*) HOSTNAME_ARG="${1#--hostname=}" ;;
    -h|--help)
      sed -n '2,26p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) echo "Unknown option: $1 (try --help)" >&2; exit 1 ;;
  esac
  shift
done

if [ "$LOCAL" -eq 1 ] && [ "$PROD" -eq 1 ]; then
  echo "--local and --prod are mutually exclusive." >&2
  exit 1
fi

log()  { printf '\033[1;36m[setup]\033[0m %s\n' "$1"; }
warn() { printf '\033[1;33m[setup]\033[0m %s\n' "$1"; }

# --- Preflight -------------------------------------------------------------
if ! command -v docker >/dev/null 2>&1; then
  echo "Docker is required but was not found on PATH. Install Docker Desktop or Docker Engine first." >&2
  exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
  echo "The 'docker compose' plugin is required (Docker Compose v2)." >&2
  exit 1
fi

# Prefer openssl for secret generation; fall back to python3.
gen_fernet_key() {
  if command -v openssl >/dev/null 2>&1; then
    # Fernet keys are url-safe base64 of 32 random bytes.
    openssl rand -base64 32 | tr '+/' '-_'
  else
    python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
  fi
}
gen_hex_secret() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 32
  else
    python3 -c "import secrets; print(secrets.token_hex(32))"
  fi
}

# Set KEY=VALUE in .env, replacing an existing (possibly empty) assignment.
# Portable across GNU and BSD sed.
set_env_var() {
  local key="$1" value="$2" tmp
  tmp="$(mktemp)"
  # Escape characters that are special on the sed replacement side.
  local esc
  esc=$(printf '%s' "$value" | sed -e 's/[&/\]/\\&/g')
  if grep -q "^${key}=" .env; then
    sed "s/^${key}=.*/${key}=${esc}/" .env > "$tmp" && mv "$tmp" .env
  else
    cat .env > "$tmp" && printf '%s=%s\n' "$key" "$value" >> "$tmp" && mv "$tmp" .env
  fi
}

env_value() { grep "^$1=" .env | head -1 | cut -d= -f2- || true; }

# --- 1. Config files -------------------------------------------------------
if [ ! -f .env ]; then
  cp .env.example .env
  log "Created .env from .env.example"
else
  log ".env already exists; leaving it untouched"
fi

if [ ! -f config.yaml ]; then
  if [ "$LOCAL" -eq 1 ]; then
    cp config.local.example.yaml config.yaml
    log "Created config.yaml from config.local.example.yaml (Ollama, embedding_dim=768)"
  elif [ "$PROD" -eq 1 ]; then
    cp config.prod.example.yaml config.yaml
    log "Created config.yaml from config.prod.example.yaml"
  else
    cp config.example.yaml config.yaml
    log "Created config.yaml from config.example.yaml"
  fi
else
  log "config.yaml already exists; leaving it untouched"
fi

# --- 2. Secrets ------------------------------------------------------------
# Generate secrets only when missing or still the placeholder value.
current_session="$(env_value SESSION_SECRET)"
case "$current_session" in
  ""|changeme_session_secret)
    set_env_var SESSION_SECRET "$(gen_hex_secret)"
    log "Generated SESSION_SECRET"
    ;;
  *) log "SESSION_SECRET already set" ;;
esac

current_enc="$(env_value ENCRYPTION_KEY)"
if [ -z "$current_enc" ]; then
  set_env_var ENCRYPTION_KEY "$(gen_fernet_key)"
  log "Generated ENCRYPTION_KEY (Fernet)"
else
  log "ENCRYPTION_KEY already set"
fi

BACKEND_PORT="$(env_value BACKEND_PORT)"; BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="$(env_value FRONTEND_PORT)"; FRONTEND_PORT="${FRONTEND_PORT:-3000}"

if [ "$LOCAL" -eq 1 ]; then
  # -------------------------------------------------------------------------
  # LOCAL MODE: Apple-Silicon-friendly. Native backend/frontend + local Ollama.
  # Only Postgres and Redis run in Docker; the app processes are meant to be
  # driven by ./dev.sh so hot-reload and container rebuilds don't get in the way.
  # -------------------------------------------------------------------------
  log "Local mode: Postgres+Redis in Docker, backend/frontend native, Ollama for LLMs."

  # Ollama preflight — warn but don't hard-fail; the user can install after.
  if ! command -v ollama >/dev/null 2>&1; then
    warn "Ollama not found on PATH. Install it from https://ollama.com/download or:"
    warn "  brew install --cask ollama"
    warn "Then run:  ollama pull nomic-embed-text && ollama pull llama3.2:3b && ollama pull qwen2.5:7b-instruct"
  else
    log "Ollama found — checking recommended models..."
    for model in nomic-embed-text llama3.2:3b qwen2.5:7b-instruct; do
      if ollama list 2>/dev/null | awk '{print $1}' | grep -qx "$model"; then
        log "  ✓ $model already pulled"
      else
        log "  → pulling $model (this can take a while the first time)"
        ollama pull "$model" || warn "  ollama pull $model failed — pull it later before syncing"
      fi
    done
  fi

  log "Starting Postgres + Redis (docker compose up postgres redis)..."
  docker compose up -d postgres redis

  log "Waiting for Postgres to be ready..."
  for _ in $(seq 1 30); do
    if docker compose exec -T postgres pg_isready -U "${POSTGRES_USER:-ck_user}" >/dev/null 2>&1; then break; fi
    sleep 1
  done

  # Ensure a Python venv + deps exist for the native backend.
  if [ ! -d backend/.venv ]; then
    log "Creating backend Python venv..."
    ( cd backend && python3 -m venv .venv && ./.venv/bin/pip install --upgrade pip >/dev/null && ./.venv/bin/pip install -r requirements.txt )
  else
    log "backend/.venv already present"
  fi

  # Install frontend deps if missing.
  if [ ! -d frontend/node_modules ]; then
    log "Installing frontend dependencies..."
    ( cd frontend && npm install )
  else
    log "frontend/node_modules already present"
  fi

  # Run migrations against the local Postgres.
  log "Running database migrations..."
  ( cd backend && PYTHONPATH=$(pwd) ./.venv/bin/alembic upgrade head )

  cat <<EOF

  Nexus is set up for local development on Apple Silicon.

    Postgres  ->  localhost:5432 (in Docker)
    Redis     ->  localhost:6379 (in Docker)
    Ollama    ->  http://localhost:11434 (native)

  Next steps:
    1. Make sure Ollama is running:            open -a Ollama
    2. Start the app (hot-reload backend + frontend):
                                               ./dev.sh
    3. Open http://localhost:${FRONTEND_PORT} and click "Create Admin Account".
    4. Copy and save the API key shown on screen — it will not be shown again.

  The default local config uses:
    - nomic-embed-text        (embeddings, 768-dim)
    - llama3.2:3b             (distill + rerank)
    - qwen2.5:7b-instruct     (synthesis)
  All configured in ./config.yaml — edit any model to taste.

EOF
  exit 0
fi

if [ "$PROD" -eq 1 ]; then
  # -------------------------------------------------------------------------
  # PROD MODE: Caddy TLS on 80/443, DB/Redis ports un-published, JSON logs,
  # all cost / rate / sync knobs on. Refuses to boot without a hostname
  # and validates the LLM provider keys are in .env before starting.
  # -------------------------------------------------------------------------
  if [ -z "$HOSTNAME_ARG" ]; then
    HOSTNAME_ARG="$(env_value PROD_HOSTNAME)"
  fi
  if [ -z "$HOSTNAME_ARG" ]; then
    warn "--prod requires --hostname <fqdn>  (or set PROD_HOSTNAME= in .env)."
    warn "Example:  ./setup.sh --prod --hostname kb.acme.com"
    exit 1
  fi
  set_env_var PROD_HOSTNAME "$HOSTNAME_ARG"
  log "Hostname pinned to $HOSTNAME_ARG"

  # LLM provider keys — refuse to boot if none are set (a prod install
  # pointing at Ollama-only would work but is a surprising default at
  # 300 concurrent users). We accept any one of the paid provider keys.
  key_present=0
  for k in ANTHROPIC_API_KEY OPENAI_API_KEY OPENROUTER_API_KEY; do
    if [ -n "$(env_value $k)" ]; then
      key_present=1
    fi
  done
  if [ "$key_present" -eq 0 ]; then
    warn "No cloud LLM provider key found in .env. Set at least one of"
    warn "  ANTHROPIC_API_KEY, OPENAI_API_KEY, OPENROUTER_API_KEY"
    warn "and re-run. (If you truly want an Ollama-only production install,"
    warn "edit config.yaml's providers block and re-run --no-build.)"
    exit 1
  fi
  log "LLM provider key(s) detected in .env."

  if [ -z "$(env_value LETSENCRYPT_EMAIL)" ]; then
    warn "LETSENCRYPT_EMAIL is unset — Caddy will still issue certs but you"
    warn "won't get expiry-notice emails from Let's Encrypt."
  fi

  if [ "$BUILD" -eq 1 ]; then
    log "Building images..."
    docker compose -f docker-compose.yml -f docker-compose.prod.yml build
  fi

  log "Starting production stack (Caddy + backend + frontend + Postgres + Redis)..."
  docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d

  BACKEND_PORT="${BACKEND_PORT:-8000}"
  log "Waiting for the backend to become healthy (migrations run on boot)..."
  ok=0
  for _ in $(seq 1 60); do
    if docker compose -f docker-compose.yml -f docker-compose.prod.yml exec -T backend \
        curl -fsS "http://localhost:${BACKEND_PORT}/api/health" >/dev/null 2>&1; then
      ok=1; break
    fi
    sleep 2
  done
  if [ "$ok" -ne 1 ]; then
    warn "Backend did not report healthy in time. Check logs with:"
    warn "  docker compose -f docker-compose.yml -f docker-compose.prod.yml logs -f backend"
    exit 1
  fi
  log "Backend is healthy."

  cat <<EOF

  Nexus is up in production mode.

    Public URL   ->  https://${HOSTNAME_ARG}
    Caddy will provision Let's Encrypt certs on first HTTPS hit.
    Postgres and Redis are NOT published on the host.

  Before going live, please review:
    [ ] cost_caps.daily_usd_ceiling in config.yaml (default \$100/day)
    [ ] rate_limits per-role tiers in config.yaml
    [ ] OIDC issuer + client_id/secret in .env if you want SSO
    [ ] Enable backups:   docker compose --profile backup up -d
    [ ] Enable metrics:   docker compose --profile observability up -d
    [ ] Rotate ENCRYPTION_KEY off the auto-generated value into secrets mgmt
    [ ] Create the first admin: https://${HOSTNAME_ARG}  and click 'Create Admin Account'

  Useful commands:
    docker compose -f docker-compose.yml -f docker-compose.prod.yml logs -f backend
    docker compose -f docker-compose.yml -f docker-compose.prod.yml down
    make backup
    make restore FROM=<file>

EOF
  exit 0
fi

# --- 3. Build & start (container mode) -------------------------------------
if [ "$BUILD" -eq 1 ]; then
  log "Building images..."
  docker compose build
fi

log "Starting services (Postgres, Redis, backend, frontend)..."
docker compose up -d

# --- 4. Wait for backend health -------------------------------------------
log "Waiting for the backend to become healthy (migrations run on boot)..."
ok=0
for _ in $(seq 1 60); do
  if curl -fsS "http://localhost:${BACKEND_PORT}/api/health" >/dev/null 2>&1; then
    ok=1; break
  fi
  sleep 2
done
if [ "$ok" -ne 1 ]; then
  warn "Backend did not report healthy in time. Check logs with: docker compose logs -f backend"
  exit 1
fi
log "Backend is healthy."

# --- 5. Optional demo data -------------------------------------------------
if [ "$SEED" -eq 1 ]; then
  log "Seeding showcase demo data..."
  docker compose exec -T backend python -m scripts.seed_showcase_data
  log "Demo data loaded."
fi

# --- 6. Done ---------------------------------------------------------------
cat <<EOF

  Nexus is up.

    Frontend  ->  http://localhost:${FRONTEND_PORT}
    Backend   ->  http://localhost:${BACKEND_PORT}
    API docs  ->  http://localhost:${BACKEND_PORT}/docs

  First run?
    1. Open http://localhost:${FRONTEND_PORT} and click "Create Admin Account".
    2. Copy and save the API key shown on screen — it will not be shown again.
    3. Configure LLM providers in config.yaml, then: docker compose restart backend

  Other commands:
    - Load demo data: make seed  (or ./setup.sh --seed)
    - Tail logs: make logs

EOF
