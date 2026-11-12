#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# Nexus setup — one command from a fresh clone to a running stack.
#
#   ./setup.sh                  Install. Asks which mode on first run (or reuses
#                               the mode this install was set up with).
#   ./setup.sh --local          Laptop mode: backend + frontend run natively with
#                               hot reload. Postgres/Redis come from Docker if it
#                               is running, otherwise from Homebrew/system
#                               Postgres — Docker is not required.
#   ./setup.sh --docker         Everything in containers, on localhost.
#   ./setup.sh --prod --hostname kb.example.com
#                               Production: Caddy + Let's Encrypt on 80/443,
#                               database not exposed, JSON logs, limits on.
#
#   ./setup.sh doctor           Check this machine and install; change nothing.
#   ./setup.sh status           What is running, and where.
#   ./setup.sh update           Get the latest version safely: snapshot first, keep
#                               your settings, data and local edits, then restart.
#   ./setup.sh update --check   Only say whether a newer version exists.
#   ./setup.sh update --no-restart   Download the update but do not reinstall / restart yet.
#   ./setup.sh stop             Stop the stack (data is kept).
#
# Options:
#   --start                 (local) start the app when setup finishes
#   --seed                  load showcase demo data
#   --no-build              (docker/prod) start without rebuilding images
#   --no-docker             (local) use native Postgres even if Docker is running
#   --with-backups          (prod) also start the nightly backup service
#   --with-observability    (prod) also start Prometheus + Grafana
#   --compliance            (prod) start from config.compliance.example.yaml (strict profile)
#   --yes                   never prompt; fail with instructions instead
#   -h, --help
#
# Works on macOS and Linux (including WSL). On Windows use Nexus.bat / setup.ps1.
# Anything missing is reported with the command that fixes it for this system.
# There is no database migration step: the app updates its own schema on start.
# Safe to re-run: existing .env, config.yaml and secrets are never overwritten.
# ---------------------------------------------------------------------------
set -euo pipefail

# The frontend build tool sends no usage data.
export NEXT_TELEMETRY_DISABLED=1
cd "$(dirname "$0")"

COMMAND="install"
MODE=""
SEED=0
BUILD=1
START=0
NO_DOCKER=0
ASSUME_YES=0
WITH_BACKUPS=0
WITH_OBSERVABILITY=0
COMPLIANCE=0
CHECK_ONLY=0
NO_RESTART=0
HOSTNAME_ARG=""

while [ $# -gt 0 ]; do
  case "$1" in
    doctor|status|update|stop|install) COMMAND="$1" ;;
    --local) [ -z "$MODE" ] || [ "$MODE" = local ] || { echo "Pick one of --local / --docker / --prod." >&2; exit 2; }; MODE="local" ;;
    --docker) [ -z "$MODE" ] || [ "$MODE" = docker ] || { echo "Pick one of --local / --docker / --prod." >&2; exit 2; }; MODE="docker" ;;
    --prod) [ -z "$MODE" ] || [ "$MODE" = prod ] || { echo "Pick one of --local / --docker / --prod." >&2; exit 2; }; MODE="prod" ;;
    --seed) SEED=1 ;;
    --no-build) BUILD=0 ;;
    --start) START=1 ;;
    --no-docker) NO_DOCKER=1 ;;
    --with-backups) WITH_BACKUPS=1 ;;
    --with-observability) WITH_OBSERVABILITY=1 ;;
    --compliance) COMPLIANCE=1 ;;
    --yes|-y) ASSUME_YES=1 ;;
    --check) CHECK_ONLY=1 ;;
    --no-restart) NO_RESTART=1 ;;
    --hostname) shift; HOSTNAME_ARG="${1:-}" ;;
    --hostname=*) HOSTNAME_ARG="${1#--hostname=}" ;;
    -h|--help) sed -n '2,36p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $1 (try --help)" >&2; exit 2 ;;
  esac
  shift
done

# --- Output helpers --------------------------------------------------------
if [ -t 1 ]; then C_B=$'\033[1;36m'; C_Y=$'\033[1;33m'; C_R=$'\033[1;31m'; C_G=$'\033[1;32m'; C_0=$'\033[0m'
else C_B=""; C_Y=""; C_R=""; C_G=""; C_0=""; fi
log()  { printf '%s[setup]%s %s\n' "$C_B" "$C_0" "$1"; }
warn() { printf '%s[setup]%s %s\n' "$C_Y" "$C_0" "$1"; }
die()  { printf '%s[setup]%s %s\n' "$C_R" "$C_0" "$1" >&2; shift; for l in "$@"; do printf '        %s\n' "$l" >&2; done; exit 1; }

interactive() { [ "$ASSUME_YES" -eq 0 ] && [ -t 0 ] && [ -t 1 ]; }

# --- .env helpers ----------------------------------------------------------
env_value() { [ -f .env ] && grep "^$1=" .env | head -1 | cut -d= -f2- || true; }

# Set KEY=VALUE in .env, replacing an existing assignment. Portable across
# GNU and BSD sed; the value may contain any character except a newline.
set_env_var() {
  local key="$1" value="$2" tmp esc
  tmp="$(mktemp)"
  esc=$(printf '%s' "$value" | sed -e 's/[&|\\]/\\&/g')
  if grep -q "^${key}=" .env; then
    sed "s|^${key}=.*|${key}=${esc}|" .env > "$tmp"
  else
    cat .env > "$tmp"; printf '%s=%s\n' "$key" "$value" >> "$tmp"
  fi
  cat "$tmp" > .env; rm -f "$tmp"
}

gen_fernet_key() {
  if command -v openssl >/dev/null 2>&1; then openssl rand -base64 32 | tr '+/' '-_'
  else python3 -c "import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"; fi
}
gen_hex() {
  if command -v openssl >/dev/null 2>&1; then openssl rand -hex "$1"
  else python3 -c "import secrets,sys; print(secrets.token_hex(int(sys.argv[1])))" "$1"; fi
}

# --- Environment probes ----------------------------------------------------
have() { command -v "$1" >/dev/null 2>&1; }

case "$(uname -s)" in
  Darwin) OS=mac ;;
  Linux)  OS=linux ;;
  MINGW*|MSYS*|CYGWIN*) OS=windows ;;
  *) OS=other ;;
esac
if   have brew;    then PKG=brew
elif have apt-get; then PKG=apt
elif have dnf;     then PKG=dnf
elif have pacman;  then PKG=pacman
elif have zypper;  then PKG=zypper
else PKG=none; fi

# The command that installs WHAT on this system — shown next to every failed
# check so the fix can be pasted as is.
fix_for() {
  case "$1:$PKG" in
    python:brew)   echo "brew install python@3.12" ;;
    python:apt)    echo "sudo apt-get install -y python3.12 python3.12-venv   (Ubuntu < 24.04: add ppa:deadsnakes/ppa first)" ;;
    python:dnf)    echo "sudo dnf install -y python3.12" ;;
    python:pacman) echo "sudo pacman -S python" ;;
    python:zypper) echo "sudo zypper install python312" ;;
    python:*)      echo "install Python 3.12+ from https://www.python.org/downloads/" ;;
    node:brew)     echo "brew install node" ;;
    node:apt)      echo "curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash - && sudo apt-get install -y nodejs" ;;
    node:dnf)      echo "sudo dnf install -y nodejs" ;;
    node:pacman)   echo "sudo pacman -S nodejs npm" ;;
    node:*)        echo "install Node.js 20+ from https://nodejs.org/" ;;
    postgres:brew) echo "brew install postgresql@17 pgvector && brew services start postgresql@17" ;;
    postgres:apt)  echo "sudo apt-get install -y postgresql postgresql-contrib && sudo systemctl enable --now postgresql" ;;
    postgres:dnf)  echo "sudo dnf install -y postgresql-server postgresql-contrib && sudo postgresql-setup --initdb && sudo systemctl enable --now postgresql" ;;
    postgres:pacman) echo "sudo pacman -S postgresql   (then initdb and: sudo systemctl enable --now postgresql)" ;;
    postgres:*)    echo "install PostgreSQL 15+ from https://www.postgresql.org/download/" ;;
    pgstart:brew)  echo "brew services start postgresql@17" ;;
    pgstart:*)     echo "sudo systemctl start postgresql" ;;
    pgvector:brew) echo "brew install pgvector   (then: brew services restart postgresql@17)" ;;
    pgvector:apt)  echo "sudo apt-get install -y postgresql-\$(pg_config --version | grep -oE '[0-9]+' | head -1)-pgvector   (needs the PGDG apt repository: https://www.postgresql.org/download/linux/)" ;;
    pgvector:dnf)  echo "sudo dnf install -y pgvector_\$(pg_config --version | grep -oE '[0-9]+' | head -1)   (from the PGDG yum repository)" ;;
    pgvector:pacman) echo "sudo pacman -S pgvector" ;;
    pgvector:*)    echo "build it from https://github.com/pgvector/pgvector#installation" ;;
    redis:brew)    echo "brew install redis && brew services start redis" ;;
    redis:apt)     echo "sudo apt-get install -y redis-server && sudo systemctl enable --now redis-server" ;;
    redis:dnf)     echo "sudo dnf install -y redis && sudo systemctl enable --now redis" ;;
    redis:*)       echo "install Redis from https://redis.io/docs/latest/operate/oss_and_stack/install/" ;;
    docker:brew)   echo "brew install --cask docker   (then open Docker Desktop once)" ;;
    docker:apt|docker:dnf|docker:pacman|docker:zypper) echo "curl -fsSL https://get.docker.com | sudo sh && sudo usermod -aG docker \$USER   (then log out and back in)" ;;
    docker:*)      echo "install Docker from https://docs.docker.com/get-docker/" ;;
    dockerstart:*) if [ "$OS" = mac ]; then echo "open -a Docker   (wait for the whale icon to stop animating)"; else echo "sudo systemctl start docker"; fi ;;
    ollama:brew)   echo "brew install --cask ollama" ;;
    ollama:*)      echo "curl -fsSL https://ollama.com/install.sh | sh" ;;
  esac
}
docker_ready() { have docker && docker compose version >/dev/null 2>&1 && docker info >/dev/null 2>&1; }

# True when `docker compose` is at least MAJOR.MINOR.
compose_at_least() {
  local v major minor
  v="$(docker compose version --short 2>/dev/null | sed 's/^v//')"
  major="${v%%.*}"; minor="${v#*.}"; minor="${minor%%.*}"
  [ -n "$major" ] && [ -n "$minor" ] || return 1
  [ "$major" -gt "$1" ] || { [ "$major" -eq "$1" ] && [ "$minor" -ge "$2" ]; }
}

port_in_use() {
  if have lsof; then lsof -iTCP:"$1" -sTCP:LISTEN -n -P >/dev/null 2>&1
  elif have ss; then ss -ltn 2>/dev/null | grep -q ":$1 "
  else (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; fi
}

# First Python >= 3.12 on PATH, or nothing.
find_python() {
  local c
  for c in python3.13 python3.12 python3; do
    if have "$c" && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' 2>/dev/null; then
      echo "$c"; return 0
    fi
  done
  return 1
}

node_major() { have node && node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0; }

file_hash() {
  if have shasum; then shasum -a 256 "$1" | cut -d' ' -f1
  elif have sha256sum; then sha256sum "$1" | cut -d' ' -f1
  else cksum "$1" | cut -d' ' -f1; fi
}

# Which LLM runtime config.yaml points at (ollama / lmstudio / cloud / none).
config_llm_runtime() {
  [ -f config.yaml ] || { echo none; return; }
  if grep -Eq '^[[:space:]]+provider:[[:space:]]*ollama' config.yaml; then echo ollama
  elif grep -Eq '^[[:space:]]+provider:[[:space:]]*lmstudio' config.yaml; then echo lmstudio
  elif grep -Eq '^[[:space:]]+provider:[[:space:]]*(anthropic|openai|openrouter)' config.yaml; then echo cloud
  else echo none; fi
}

PG_USER() { local v; v="$(env_value POSTGRES_USER)"; echo "${v:-ck_user}"; }
PG_DB()   { local v; v="$(env_value POSTGRES_DB)"; echo "${v:-nexus}"; }
PG_PORT() { local v; v="$(env_value POSTGRES_PORT)"; echo "${v:-5432}"; }
PG_PASS() { env_value POSTGRES_PASSWORD; }

# How to reach PostgreSQL as an administrator on this machine. Homebrew makes
# the login user a superuser; Linux packages reserve that for the `postgres`
# system user, reached through sudo. Sets PG_ADMIN; "$1" = prompt allows a
# sudo password prompt.
PG_ADMIN=""
_pg_is_admin="SELECT 1 FROM pg_roles WHERE rolname = current_user AND (rolsuper OR (rolcreaterole AND rolcreatedb))"
detect_pg_admin() {
  local port; port="$(PG_PORT)"
  PG_ADMIN=""
  if psql -h localhost -p "$port" -d postgres -Atc "$_pg_is_admin" 2>/dev/null | grep -q 1; then PG_ADMIN="psql -h localhost -p $port"
  elif psql -p "$port" -d postgres -Atc "$_pg_is_admin" 2>/dev/null | grep -q 1; then PG_ADMIN="psql -p $port"
  elif have sudo && sudo -n -u postgres psql -p "$port" -d postgres -Atc "SELECT 1" 2>/dev/null | grep -q 1; then PG_ADMIN="sudo -n -u postgres psql -p $port"
  elif have sudo && [ "${1:-}" = prompt ] && interactive; then
    log "Creating the Nexus database needs PostgreSQL's admin user — sudo may ask for your password."
    if sudo -u postgres psql -p "$port" -d postgres -Atc "SELECT 1" 2>/dev/null | grep -q 1; then PG_ADMIN="sudo -u postgres psql -p $port"; fi
  fi
  [ -n "$PG_ADMIN" ]
}

compose() {
  if [ "$MODE" = prod ]; then docker compose -f docker-compose.yml -f docker-compose.prod.yml "$@"
  else docker compose "$@"; fi
}

# ---------------------------------------------------------------------------
# doctor — read-only checks. Prints one line per check; returns the number of
# blocking problems for the given mode.
# ---------------------------------------------------------------------------
DOCTOR_FAILS=0
ok()   { printf '  %s✓%s %s\n' "$C_G" "$C_0" "$1"; }
note() { printf '  %s!%s %s\n' "$C_Y" "$C_0" "$1"; [ -z "${2:-}" ] || printf '      %s\n' "$2"; }
bad()  { printf '  %s✗%s %s\n' "$C_R" "$C_0" "$1"; [ -z "${2:-}" ] || printf '      fix: %s\n' "$2"; DOCTOR_FAILS=$((DOCTOR_FAILS + 1)); }

doctor() {
  local mode="$1" py
  DOCTOR_FAILS=0
  echo "Checking this machine for a ${mode} install:"

  if [ "$mode" = docker ] || [ "$mode" = prod ]; then
    if ! have docker; then bad "Docker is not installed" "$(fix_for docker)"
    elif ! docker compose version >/dev/null 2>&1; then bad "The 'docker compose' plugin (Compose v2) is missing" "https://docs.docker.com/compose/install/"
    elif ! docker info >/dev/null 2>&1; then
      if [ "$OS" = linux ] && docker info 2>&1 | grep -qi "permission denied"; then
        bad "Docker is running but this user may not use it" "sudo usermod -aG docker \$USER   (then log out and back in)"
      else bad "Docker is installed but not running" "$(fix_for dockerstart)"; fi
    else
      ok "Docker $(docker version --format '{{.Server.Version}}' 2>/dev/null) with Compose $(docker compose version --short 2>/dev/null)"
      if [ "$mode" = prod ] && ! compose_at_least 2 24; then
        bad "Compose 2.24+ is required for the production overlay" "upgrade Docker / the compose plugin"
      fi
    fi
  fi

  if [ "$mode" = prod ]; then
    local host; host="${HOSTNAME_ARG:-$(env_value PROD_HOSTNAME)}"
    if [ -z "$host" ]; then bad "No hostname given" "./setup.sh --prod --hostname kb.example.com"
    else
      ok "Hostname: $host"
      if have dig; then
        if [ -z "$(dig +short "$host" 2>/dev/null | head -1)" ]; then
          note "$host does not resolve yet" "point its DNS A record at this server, or Let's Encrypt cannot issue a certificate"
        else ok "$host resolves to $(dig +short "$host" | head -1)"; fi
      fi
    fi
    local k found=0
    for k in ANTHROPIC_API_KEY OPENAI_API_KEY OPENROUTER_API_KEY; do [ -z "$(env_value $k)" ] || found=1; done
    if [ "$found" -eq 1 ]; then ok "A cloud LLM provider key is set in .env"
    else bad "No LLM provider key in .env" "set ANTHROPIC_API_KEY, OPENAI_API_KEY or OPENROUTER_API_KEY in .env"; fi
    # Only meaningful before the stack is up (afterwards Caddy holds them).
    if ! docker_ready || [ -z "$(compose ps -q caddy 2>/dev/null)" ]; then
      for p in 80 443; do
        if port_in_use "$p"; then bad "Port $p is already in use" "stop the web server using it (Caddy needs 80 and 443)"; else ok "Port $p is free"; fi
      done
    fi
  fi

  if [ "$mode" = docker ] && { ! docker_ready || [ -z "$(docker compose ps -q 2>/dev/null)" ]; }; then
    local spec name def val
    for spec in FRONTEND_PORT:3000 BACKEND_PORT:8000 POSTGRES_PORT:5432 REDIS_PORT:6379; do
      name="${spec%%:*}"; def="${spec##*:}"; val="$(env_value "$name")"; val="${val:-$def}"
      if port_in_use "$val"; then note "Port $val ($name) is taken by another program" "setup will pick a free port and record it in .env"; fi
    done
  fi

  if [ "$mode" = local ]; then
    if py="$(find_python)"; then
      ok "Python $($py -c 'import platform; print(platform.python_version())') ($py)"
      "$py" -c 'import venv, ensurepip' 2>/dev/null || bad "Python's venv module is missing" "sudo apt-get install -y python3-venv   (or python3.12-venv)"
    else bad "Python 3.12 or newer is required" "$(fix_for python)"; fi

    if [ "$(node_major)" -ge 20 ]; then ok "Node.js $(node -v)"
    else bad "Node.js 20 or newer is required$(have node && echo " (found $(node -v))")" "$(fix_for node)"; fi
    have npm || bad "npm is missing" "$(fix_for node)"

    local p
    for p in BACKEND_PORT:8000 FRONTEND_PORT:3000; do
      val="$(env_value "${p%%:*}")"; val="${val:-${p##*:}}"
      if port_in_use "$val" && ! curl -fsS -m 2 "http://localhost:$(v=$(env_value BACKEND_PORT); echo "${v:-8000}")/api/health" >/dev/null 2>&1; then
        note "Port $val is taken by another program" "stop it, or set ${p%%:*}=<free port> in .env"
      fi
    done

    if [ "$NO_DOCKER" -eq 0 ] && docker_ready; then
      ok "Docker is running — Postgres and Redis will run in containers"
    else
      if ! have psql; then
        bad "Neither a running Docker nor PostgreSQL was found" "$(fix_for postgres)"
        have docker && note "Docker is installed but not running — starting it is the other way to get a database" "$(fix_for dockerstart)"
      elif ! pg_isready -q -h localhost -p "$(PG_PORT)" 2>/dev/null; then
        bad "PostgreSQL is installed but not accepting connections on port $(PG_PORT)" "$(fix_for pgstart)"
      else
        ok "PostgreSQL is running on port $(PG_PORT) (native)"
        if detect_pg_admin; then
          if $PG_ADMIN -d postgres -Atc "SELECT 1 FROM pg_available_extensions WHERE name='vector'" 2>/dev/null | grep -q 1; then
            ok "pgvector extension is available"
          else bad "The pgvector extension is not installed" "$(fix_for pgvector)"; fi
        else
          note "Could not check for pgvector without database admin access" "setup will ask for sudo to act as the postgres user; if it then fails: $(fix_for pgvector)"
        fi
      fi
      if have redis-cli && redis-cli -p "$(v=$(env_value REDIS_PORT); echo "${v:-6379}")" ping >/dev/null 2>&1; then ok "Redis is running"
      else note "Redis is not running — the app works, but without rate limits or shared caches" "$(fix_for redis)"; fi
    fi

    case "$(config_llm_runtime)" in
      ollama)
        if ! have ollama; then note "config.yaml uses Ollama, which is not installed" "$(fix_for ollama)   (or choose another provider under Settings → LLM Providers)"
        elif ! curl -fsS -m 2 http://localhost:11434/api/tags >/dev/null 2>&1; then note "Ollama is installed but not running" "$([ "$OS" = mac ] && echo "open -a Ollama" || echo "ollama serve &")"
        else ok "Ollama is running"; fi ;;
      lmstudio)
        if curl -fsS -m 2 http://localhost:1234/v1/models >/dev/null 2>&1; then ok "LM Studio server is running"
        else note "config.yaml uses LM Studio, whose server is not reachable on :1234" "open LM Studio → Developer → Start Server, and load the models named in config.yaml"; fi ;;
      cloud) ok "config.yaml uses a cloud LLM provider" ;;
      none) : ;;
    esac
  fi

  if [ -f .env ]; then
    ok ".env exists"
    case "$(env_value SESSION_SECRET)" in ""|changeme_session_secret) note "SESSION_SECRET is not set (setup generates it)";; esac
    [ -n "$(env_value ENCRYPTION_KEY)$(env_value ENCRYPTION_KEYS)" ] || note "ENCRYPTION_KEY is not set (setup generates it) — source credentials would be stored unencrypted"
    if [ "$mode" != local ] && [ "$(PG_PASS)" = "changeme_postgres_password" ]; then
      note "POSTGRES_PASSWORD is still the template value" "it only matters if the database port is reachable from outside this machine"
    fi
  else note ".env does not exist yet (setup creates it)"; fi
  [ -f config.yaml ] && ok "config.yaml exists" || note "config.yaml does not exist yet (setup creates it)"

  local free_kb
  free_kb="$(df -Pk . | awk 'NR==2 {print $4}')"
  if [ "${free_kb:-0}" -lt 5242880 ]; then note "Less than 5 GB of free disk space here"; else ok "Disk space: $((free_kb / 1048576)) GB free"; fi

  echo
  if [ "$DOCTOR_FAILS" -eq 0 ]; then echo "  Ready."
  else
    echo "  $DOCTOR_FAILS problem(s) to fix first. Run the 'fix:' command under each ✗, then run this again."
    if [ "$mode" = local ] && docker_ready; then echo "  Or skip them: Docker is running here, so ./setup.sh --docker needs none of the above."; fi
  fi
  return 0
}

# ---------------------------------------------------------------------------
# Mode selection — flag > saved mode > question > sensible default.
# ---------------------------------------------------------------------------
SAVED_MODE="$(env_value NEXUS_MODE)"
choose_mode() {
  [ -z "$MODE" ] || return 0
  if [ -n "$SAVED_MODE" ]; then MODE="$SAVED_MODE"; log "Using this install's mode: $MODE  (override with --local / --docker / --prod)"; return 0; fi
  if interactive; then
    echo
    echo "  How do you want to run Nexus?"
    echo "    1) On this laptop, for trying it out or developing   (--local)"
    echo "    2) On this machine, everything in Docker             (--docker)"
    echo "    3) On a server, for your team, with HTTPS            (--prod)"
    printf '  Choose [1-3] (default 1): '
    local a; read -r a
    case "$a" in 2) MODE=docker ;; 3) MODE=prod ;; *) MODE=local ;; esac
  elif docker_ready; then MODE=docker
  else MODE=local; fi
}

# ---------------------------------------------------------------------------
# Shared install steps
# ---------------------------------------------------------------------------
ensure_env_and_config() {
  if [ ! -f .env ]; then
    cp .env.example .env
    chmod 600 .env
    # A fresh install gets its own database password instead of the template
    # one. Never done for an existing .env: the database volume was
    # initialised with whatever password is already there.
    local pw; pw="$(gen_hex 16)"
    set_env_var POSTGRES_PASSWORD "$pw"
    set_env_var DATABASE_URL "postgresql+asyncpg://$(PG_USER):${pw}@localhost:$(PG_PORT)/$(PG_DB)"
    log "Created .env (with a generated database password)"
  else
    log ".env already exists; leaving it untouched"
  fi

  if [ ! -f config.yaml ] && [ "$COMPLIANCE" -eq 1 ]; then
    cp config.compliance.example.yaml config.yaml
    log "Created config.yaml from config.compliance.example.yaml (strict compliance profile)"
    log "Before users sign in: set up single sign-on and name your model providers in config.yaml (see docs/wiki/12_compliance.md)"
  elif [ ! -f config.yaml ]; then
    case "$MODE" in
      local) cp config.local.example.yaml config.yaml; log "Created config.yaml from config.local.example.yaml (Ollama, 768-dim embeddings)" ;;
      prod)  cp config.prod.example.yaml config.yaml;  log "Created config.yaml from config.prod.example.yaml" ;;
      *)     cp config.example.yaml config.yaml;       log "Created config.yaml from config.example.yaml" ;;
    esac
  else
    log "config.yaml already exists; leaving it untouched"
    [ "$COMPLIANCE" -eq 0 ] || log "--compliance only applies to a new config.yaml; to switch an existing one, set compliance.profile: strict in it"
  fi

  case "$(env_value SESSION_SECRET)" in
    ""|changeme_session_secret) set_env_var SESSION_SECRET "$(gen_hex 32)"; log "Generated SESSION_SECRET" ;;
  esac
  if [ -z "$(env_value PRIVACY_PEPPER)" ]; then
    set_env_var PRIVACY_PEPPER "$(gen_hex 32)"; log "Generated PRIVACY_PEPPER (used for pseudonyms in admin views)"
  fi
  if [ -z "$(env_value ENCRYPTION_KEY)" ] && [ -z "$(env_value ENCRYPTION_KEYS)" ]; then
    set_env_var ENCRYPTION_KEY "$(gen_fernet_key)"
    log "Generated ENCRYPTION_KEY — back it up: it is needed to read stored source credentials"
  fi
  set_env_var NEXUS_MODE "$MODE"
}

wait_for_backend() {
  local url="$1" i
  log "Waiting for the backend to become healthy..."
  for i in $(seq 1 90); do
    if [ "$MODE" = prod ]; then
      compose exec -T backend curl -fsS "http://localhost:8000/api/health" >/dev/null 2>&1 && return 0
    else
      curl -fsS "$url" >/dev/null 2>&1 && return 0
    fi
    sleep 2
  done
  return 1
}

# ---------------------------------------------------------------------------
# local — native backend + frontend
# ---------------------------------------------------------------------------
provision_native_postgres() {
  local user db port pass
  user="$(PG_USER)"; db="$(PG_DB)"; port="$(PG_PORT)"; pass="$(PG_PASS)"
  export PGOPTIONS="-c client_min_messages=warning"
  detect_pg_admin prompt || die "Cannot administer PostgreSQL to create the Nexus database." \
      "Create it yourself, then run ./setup.sh again:" \
      "  sudo -u postgres psql -c \"CREATE ROLE ${user} LOGIN PASSWORD '<POSTGRES_PASSWORD from .env>'\"" \
      "  sudo -u postgres psql -c \"CREATE DATABASE ${db} OWNER ${user}\"" \
      "  sudo -u postgres psql -d ${db} -c \"CREATE EXTENSION vector; CREATE EXTENSION pg_trgm;\""
  local admin="$PG_ADMIN -v ON_ERROR_STOP=1 -q"

  if ! $admin -d postgres -Atc "SELECT 1 FROM pg_roles WHERE rolname='${user}'" | grep -q 1; then
    $admin -d postgres -c "CREATE ROLE \"${user}\" LOGIN PASSWORD '${pass//\'/\'\'}'" >/dev/null
    log "Created database role ${user}"
  fi
  if ! $admin -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname='${db}'" | grep -q 1; then
    $admin -d postgres -c "CREATE DATABASE \"${db}\" OWNER \"${user}\"" >/dev/null
    log "Created database ${db}"
  fi
  # Extensions need a superuser, which the app's own role is not.
  $admin -d "$db" -c "CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS pg_trgm;" >/dev/null \
    || die "Could not enable the pgvector extension in database ${db}." "$(fix_for pgvector)"

  if ! PGPASSWORD="$pass" psql -h localhost -p "$port" -U "$user" -d "$db" -Atc "SELECT 1" >/dev/null 2>&1; then
    die "Cannot log in to database ${db} as ${user} with the password in .env." \
        "If the role already existed, its password differs. Either put the real one in" \
        "POSTGRES_PASSWORD and DATABASE_URL in .env, or reset it to the .env value:" \
        "  ${PG_ADMIN} -d postgres -c \"ALTER ROLE ${user} PASSWORD '<POSTGRES_PASSWORD from .env>'\"" \
        "On Linux, also check pg_hba.conf allows password logins from 127.0.0.1 (scram-sha-256)."
  fi
}

install_local() {
  doctor local
  [ "$DOCTOR_FAILS" -eq 0 ] || die "Fix the problem(s) above, then run ./setup.sh --local again."
  echo
  ensure_env_and_config

  if [ "$NO_DOCKER" -eq 0 ] && docker_ready; then
    log "Starting Postgres + Redis in Docker..."
    docker compose up -d postgres redis
    local i
    for i in $(seq 1 30); do
      docker compose exec -T postgres pg_isready -U "$(PG_USER)" >/dev/null 2>&1 && break
      sleep 1
    done
  else
    log "Using the PostgreSQL already running on this machine (port $(PG_PORT))."
    provision_native_postgres
  fi

  # Backend dependencies — re-synced whenever requirements.txt changes, so a
  # `git pull` that adds a package cannot leave a stale venv behind.
  local py want have_stamp
  py="$(find_python)"
  if [ ! -x backend/.venv/bin/python ]; then
    log "Creating the backend virtualenv ($py)..."
    ( cd backend && "$py" -m venv .venv )
    rm -f .nexus-setup/backend-deps.sha
  fi
  want="$(file_hash backend/requirements.txt)"
  mkdir -p .nexus-setup
  have_stamp="$(cat .nexus-setup/backend-deps.sha 2>/dev/null || true)"
  if [ "$want" != "$have_stamp" ]; then
    log "Installing backend dependencies (first run takes a few minutes)..."
    ( cd backend && ./.venv/bin/python -m pip install --quiet --upgrade pip && ./.venv/bin/python -m pip install --quiet -r requirements.txt )
    echo "$want" > .nexus-setup/backend-deps.sha
  else
    log "Backend dependencies are up to date"
  fi

  local lock="frontend/package-lock.json"; [ -f "$lock" ] || lock="frontend/package.json"
  want="$(file_hash "$lock")"
  # Stamps live outside node_modules: npm removes files it does not own there.
  have_stamp="$(cat .nexus-setup/frontend-deps.sha 2>/dev/null || true)"
  if [ "$want" != "$have_stamp" ] || [ ! -d frontend/node_modules ]; then
    log "Installing frontend dependencies..."
    ( cd frontend && npm install --no-fund --no-audit --loglevel=error )
    echo "$want" > .nexus-setup/frontend-deps.sha
  else
    log "Frontend dependencies are up to date"
  fi

  if [ "$(config_llm_runtime)" = ollama ] && have ollama && curl -fsS -m 2 http://localhost:11434/api/tags >/dev/null 2>&1; then
    local model
    for model in $(grep -E '^[[:space:]]+model:' config.yaml | awk '{print $2}' | sort -u); do
      if ollama list 2>/dev/null | awk '{print $1}' | grep -qx -e "$model" -e "${model}:latest"; then
        log "  model $model is ready"
      else
        log "  pulling model $model (one-time download)..."
        ollama pull "$model" || warn "  could not pull $model — run 'ollama pull $model' before syncing a source"
      fi
    done
  fi

  local fp; fp="$(env_value FRONTEND_PORT)"; fp="${fp:-3000}"
  if [ "$START" -eq 1 ]; then
    log "Setup complete — starting Nexus at http://localhost:${fp}  (Ctrl+C stops it)"
    exec ./dev.sh
  fi
  cat <<EOT

  Nexus is set up.

    Start it:   ./dev.sh          (backend + frontend with hot reload; Ctrl+C stops both)
    Then open:  http://localhost:${fp}   and click "Create Admin Account"

  Models and providers live in ./config.yaml. Check the install any time: ./setup.sh doctor

EOT
}

# ---------------------------------------------------------------------------
# docker — everything in containers, on localhost
# ---------------------------------------------------------------------------
install_docker() {
  doctor docker
  [ "$DOCTOR_FAILS" -eq 0 ] || die "Fix the problem(s) above, then run ./setup.sh --docker again." \
      "No Docker on this machine? Use ./setup.sh --local instead — it does not need it."
  echo
  ensure_env_and_config

  # A port already used by something else on this machine (a local Postgres on
  # 5432 is the usual one) would stop the stack from starting. Pick the next
  # free one and record it — only before the stack exists, never under it.
  if [ -z "$(docker compose ps -q 2>/dev/null)" ]; then
    local spec name def val try
    for spec in FRONTEND_PORT:3000 BACKEND_PORT:8000 POSTGRES_PORT:5432 REDIS_PORT:6379; do
      name="${spec%%:*}"; def="${spec##*:}"; val="$(env_value "$name")"; val="${val:-$def}"
      if port_in_use "$val"; then
        try=$((val + 1)); while port_in_use "$try"; do try=$((try + 1)); done
        set_env_var "$name" "$try"
        warn "Port $val is in use by another program — using $try for $name (saved in .env)"
      fi
    done
  fi

  if [ "$BUILD" -eq 1 ]; then log "Building images (first build takes several minutes)..."; docker compose build; fi
  log "Starting Postgres, Redis, backend, frontend..."
  docker compose up -d

  local bp fp
  bp="$(env_value BACKEND_PORT)"; bp="${bp:-8000}"
  fp="$(env_value FRONTEND_PORT)"; fp="${fp:-3000}"
  wait_for_backend "http://localhost:${bp}/api/health" \
    || die "The backend did not become healthy in time." "Look at the logs:  docker compose logs --tail=80 backend"
  log "Backend is healthy."

  if [ "$SEED" -eq 1 ]; then
    log "Loading showcase demo data..."
    docker compose exec -T backend python -m scripts.seed_showcase_data
  fi

  cat <<EOT

  Nexus is up.

    Open:      http://localhost:${fp}    and click "Create Admin Account"
    API docs:  http://localhost:${bp}/docs

  Next: choose your LLM providers under Settings → LLM Providers (or in config.yaml,
  then: docker compose restart backend).

    Logs:    docker compose logs -f        Stop:    ./setup.sh stop
    Update:  ./setup.sh update             Check:   ./setup.sh doctor

EOT
}

# ---------------------------------------------------------------------------
# prod — Caddy TLS, nothing but 80/443 exposed
# ---------------------------------------------------------------------------
install_prod() {
  [ -f .env ] || { cp .env.example .env; chmod 600 .env; set_env_var POSTGRES_PASSWORD "$(gen_hex 16)"; log "Created .env (with a generated database password)"; }

  [ -n "$HOSTNAME_ARG" ] || HOSTNAME_ARG="$(env_value PROD_HOSTNAME)"
  if [ -z "$HOSTNAME_ARG" ] && interactive; then
    printf '  Public hostname for Nexus (e.g. kb.example.com): '; read -r HOSTNAME_ARG
  fi
  [ -n "$HOSTNAME_ARG" ] || die "Production mode needs a hostname." "./setup.sh --prod --hostname kb.example.com"
  set_env_var PROD_HOSTNAME "$HOSTNAME_ARG"

  local k found=0
  for k in ANTHROPIC_API_KEY OPENAI_API_KEY OPENROUTER_API_KEY; do [ -z "$(env_value $k)" ] || found=1; done
  if [ "$found" -eq 0 ] && interactive; then
    echo "  Nexus needs one LLM provider key. It is written to .env on this machine only."
    echo "    1) Anthropic   2) OpenAI   3) OpenRouter"
    printf '  Provider [1-3] (default 1): '; local p key var; read -r p
    case "$p" in 2) var=OPENAI_API_KEY ;; 3) var=OPENROUTER_API_KEY ;; *) var=ANTHROPIC_API_KEY ;; esac
    printf '  %s (input hidden): ' "$var"; read -rs key; echo
    [ -z "$key" ] || set_env_var "$var" "$key"
  fi
  if [ -z "$(env_value LETSENCRYPT_EMAIL)" ] && interactive; then
    printf "  Email for Let's Encrypt expiry notices (optional, Enter to skip): "; local em; read -r em
    [ -z "$em" ] || set_env_var LETSENCRYPT_EMAIL "$em"
  fi

  doctor prod
  [ "$DOCTOR_FAILS" -eq 0 ] || die "Fix the problem(s) above, then run ./setup.sh --prod again."
  echo
  ensure_env_and_config

  # Persisted so plain `docker compose ...`, `make logs`, `make backup` and
  # `./setup.sh update` all act on the production stack without extra flags.
  set_env_var COMPOSE_FILE "docker-compose.yml:docker-compose.prod.yml"
  local profiles; profiles="$(env_value COMPOSE_PROFILES)"
  add_profile() { case ",$profiles," in *",$1,"*) ;; *) profiles="${profiles:+$profiles,}$1" ;; esac; }
  [ "$WITH_BACKUPS" -eq 0 ] || add_profile backup
  [ "$WITH_OBSERVABILITY" -eq 0 ] || add_profile observability
  [ -z "$profiles" ] || set_env_var COMPOSE_PROFILES "$profiles"

  if [ "$BUILD" -eq 1 ]; then log "Building images (first build takes several minutes)..."; compose build; fi
  log "Starting the production stack..."
  compose up -d

  wait_for_backend "" || die "The backend did not become healthy in time." "Look at the logs:  docker compose logs --tail=80 backend"
  log "Backend is healthy."

  cat <<EOT

  Nexus is up in production mode.

    Open:  https://${HOSTNAME_ARG}    and click "Create Admin Account"
    Caddy requests the TLS certificate on the first HTTPS request (DNS must point here).
    Only ports 80 and 443 are published; Postgres and Redis are internal.

  Before inviting your team:
    [ ] Back up ENCRYPTION_KEY from .env somewhere safe (needed to restore source credentials)
    [ ] Review cost_caps.daily_usd_ceiling and rate_limits in config.yaml
$( case ",$profiles," in *,backup,*) echo "    [x] Nightly backups are running (set BACKUP_S3_* in .env for off-site copies)";; *) echo "    [ ] Turn on nightly backups:   ./setup.sh --prod --with-backups";; esac )
$( case ",$profiles," in *,observability,*) echo "    [x] Prometheus + Grafana are running";; *) echo "    [ ] Turn on metrics dashboards: ./setup.sh --prod --with-observability";; esac )

    Logs:    docker compose logs -f backend     Update:  ./setup.sh update
    Status:  ./setup.sh status                  Stop:    ./setup.sh stop

EOT
}

# ---------------------------------------------------------------------------
# status / stop / update
# ---------------------------------------------------------------------------
cmd_status() {
  local mode="${MODE:-$SAVED_MODE}" bp fp
  [ -n "$mode" ] || die "Nexus has not been set up here yet." "Run ./setup.sh"
  MODE="$mode"
  bp="$(env_value BACKEND_PORT)"; bp="${bp:-8000}"
  fp="$(env_value FRONTEND_PORT)"; fp="${fp:-3000}"
  echo "Mode: $mode"
  case "$mode" in
    local)
      if curl -fsS -m 3 "http://localhost:${bp}/api/health" >/dev/null 2>&1; then echo "  backend   running   http://localhost:${bp}"; else echo "  backend   stopped   (start with ./dev.sh)"; fi
      if curl -fsS -m 3 -o /dev/null "http://localhost:${fp}" 2>/dev/null; then echo "  frontend  running   http://localhost:${fp}"; else echo "  frontend  stopped"; fi
      ;;
    *)
      docker_ready || die "Docker is not running."
      compose ps
      [ "$mode" != prod ] || echo "URL: https://$(env_value PROD_HOSTNAME)"
      [ "$mode" != docker ] || echo "URL: http://localhost:${fp}"
      ;;
  esac
}

cmd_stop() {
  MODE="${MODE:-$SAVED_MODE}"
  case "$MODE" in
    local) if docker_ready && [ -n "$(docker compose ps -q 2>/dev/null)" ]; then docker compose stop; fi
           log "Stopped. (The app itself stops with Ctrl+C in the ./dev.sh terminal.)" ;;
    docker|prod) compose stop; log "Stopped. Data is kept; start again with ./setup.sh --no-build" ;;
    *) die "Nexus has not been set up here yet." ;;
  esac
}

# Copy everything an update could conceivably affect to a dated folder:
# settings, secrets, and a database dump. Best effort for the dump — the
# update itself never deletes data — but worth having before any upgrade.
snapshot_before_update() {
  local dir=".nexus-setup/backups/$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$dir"
  chmod 700 .nexus-setup/backups "$dir" 2>/dev/null || true
  [ ! -f .env ] || cp -p .env "$dir/env"
  [ ! -f config.yaml ] || cp -p config.yaml "$dir/config.yaml"
  git rev-parse HEAD > "$dir/commit" 2>/dev/null || true

  local dumped=0
  case "$MODE" in
    docker|prod)
      if docker_ready && [ -n "$(compose ps -q postgres 2>/dev/null)" ]; then
        compose exec -T postgres pg_dump -U "$(PG_USER)" -Fc "$(PG_DB)" > "$dir/database.dump" 2>/dev/null && dumped=1
      fi ;;
    local)
      if have pg_dump; then
        PGPASSWORD="$(PG_PASS)" pg_dump -h localhost -p "$(PG_PORT)" -U "$(PG_USER)" -Fc "$(PG_DB)" > "$dir/database.dump" 2>/dev/null && dumped=1
      fi ;;
  esac
  if [ "$dumped" -eq 1 ]; then log "Snapshot saved to $dir (settings + database)"
  else rm -f "$dir/database.dump"; warn "Snapshot saved to $dir (settings only — the database could not be dumped; it is not modified by the download)"; fi

  # Keep the five most recent snapshots.
  ls -1d .nexus-setup/backups/*/ 2>/dev/null | sort | awk '{a[NR]=$0} END {for (i=1; i<=NR-5; i++) print a[i]}' | while read -r old; do rm -rf "$old"; done
  SNAPSHOT_DIR="$dir"
}

cmd_update() {
  MODE="${MODE:-$SAVED_MODE}"
  [ -n "$MODE" ] || die "Nexus has not been set up here yet." "Run ./setup.sh"
  if [ ! -d .git ] || ! have git; then
    [ "$CHECK_ONLY" -eq 0 ] || die "This folder is not a git checkout, so there is nothing to compare against."
    warn "Not a git checkout — re-applying setup with the code already here."
    exec ./setup.sh install "--$MODE" --yes
  fi

  local upstream behind ahead before
  upstream="$(git rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null || true)"
  [ -n "$upstream" ] || die "This branch does not track a remote branch, so there is nowhere to update from." \
      "Set one with:  git branch --set-upstream-to=origin/main"
  log "Checking for a newer version..."
  git fetch --quiet --tags || die "Could not reach the repository to check for updates." "Check the network connection and try again."
  behind="$(git rev-list --count "HEAD..$upstream")"
  ahead="$(git rev-list --count "$upstream..HEAD")"

  if [ "$behind" -eq 0 ]; then
    log "Already up to date ($(git describe --tags --always 2>/dev/null))."
    return 0
  fi
  echo
  echo "  $behind update(s) available:"
  git log --no-merges --format='    - %s' "HEAD..$upstream" | head -15
  [ "$behind" -le 15 ] || echo "    … and $((behind - 15)) more"
  echo
  if [ "$CHECK_ONLY" -eq 1 ]; then
    echo "  Install them with:  ./setup.sh update"
    return 0
  fi

  # History that cannot be fast-forwarded means this copy and the repository
  # have diverged. Guessing how to combine them could lose work, so stop.
  if [ "$ahead" -gt 0 ]; then
    die "This copy has $ahead commit(s) the repository does not, so it cannot be updated automatically." \
        "Nothing was changed. Push or set aside your commits first, e.g.:" \
        "  git branch my-work && git reset --hard $upstream     (your commits stay on 'my-work')"
  fi

  snapshot_before_update
  before="$(git rev-parse HEAD)"

  # Edits to tracked files are set aside, the update applied, and the edits
  # put back. .env, config.yaml and uploads are untracked and never touched.
  local stashed=0
  if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
    git stash push --quiet -m "nexus-update $(date +%Y-%m-%dT%H:%M:%S)" && stashed=1
    log "Your local edits were set aside for the update."
  fi

  if ! git merge --ff-only --quiet "$upstream"; then
    [ "$stashed" -eq 0 ] || git stash pop --quiet || true
    die "The update could not be applied; nothing was changed." \
        "A file that is new in the update probably already exists here untracked. Move it aside and retry."
  fi
  log "Updated $(git rev-parse --short "$before") → $(git rev-parse --short HEAD)."

  if [ "$stashed" -eq 1 ]; then
    if git stash pop --quiet 2>/dev/null; then
      log "Your local edits were put back."
    else
      # The update changed the same lines. Keep the new version working and
      # leave the edits safely in the stash rather than half-applied.
      git checkout --quiet -- . 2>/dev/null || true
      git reset --quiet --hard HEAD
      warn "Your local edits overlap with the update, so they were NOT re-applied — they are saved, not lost."
      warn "  See them:    git stash show -p stash@{0}"
      warn "  Re-apply:    git stash pop      (then resolve the conflicts)"
    fi
  fi

  echo
  echo "  To go back to the previous version:"
  echo "    git reset --hard $(git rev-parse --short "$before")  &&  ./setup.sh"
  [ ! -f "${SNAPSHOT_DIR:-}/database.dump" ] || echo "    database as it was: $SNAPSHOT_DIR/database.dump  (restore with pg_restore --clean)"
  echo

  if [ "$NO_RESTART" -eq 1 ]; then
    log "Downloaded. Run ./setup.sh when you are ready to restart on the new version."
    return 0
  fi
  # Re-exec: the script itself may have changed. The app updates its own
  # database schema when it starts — nothing else to run.
  exec ./setup.sh install "--$MODE" --yes
}

# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------
if [ "$OS" = windows ]; then
  die "This script is for macOS and Linux." \
      "On Windows, double-click Nexus.bat (or run:  powershell -ExecutionPolicy Bypass -File setup.ps1)." \
      "Inside WSL this script works as on Linux."
fi

case "$COMMAND" in
  doctor)
    [ -n "$MODE" ] || MODE="${SAVED_MODE:-}"
    if [ -z "$MODE" ]; then if docker_ready; then MODE=docker; else MODE=local; fi; fi
    doctor "$MODE"; [ "$DOCTOR_FAILS" -eq 0 ] || exit 1 ;;
  status) cmd_status ;;
  stop)   cmd_stop ;;
  update) cmd_update ;;
  install)
    choose_mode
    case "$MODE" in
      local)  install_local ;;
      docker) install_docker ;;
      prod)   install_prod ;;
    esac ;;
esac
