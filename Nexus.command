#!/bin/bash
# ---------------------------------------------------------------------------
# Nexus — double-click to install and start (macOS).
#
# Finder opens this in Terminal. The first run installs what is missing (after
# asking), sets Nexus up, starts it and opens it in your browser. Every later
# double-click just starts it. Close the Terminal window (or Ctrl+C) to stop.
#
# Everything it does is `./setup.sh --local --start`; this file only adds the
# parts a terminal user would do by hand: installing prerequisites with
# Homebrew and opening the browser.
# ---------------------------------------------------------------------------
cd "$(dirname "$0")" || exit 1

B=$'\033[1m'; R=$'\033[1;31m'; G=$'\033[1;32m'; N=$'\033[0m'
say()  { printf '\n%s%s%s\n' "$B" "$1" "$N"; }
fail() {
  printf '\n%s%s%s\n' "$R" "$1" "$N"; shift
  for line in "$@"; do printf '  %s\n' "$line"; done
  printf '\nPress any key to close this window.'; read -rsn1; echo; exit 1
}
ask() { printf '%s [Y/n] ' "$1"; read -r reply; case "$reply" in n|N|no|No) return 1 ;; *) return 0 ;; esac; }

[ "$(uname)" = "Darwin" ] || fail "This launcher is for macOS." "On Linux run:  ./setup.sh --local --start"

# Homebrew installs outside the default PATH of a double-clicked script, and
# postgresql@17 is keg-only (its psql is not linked into the brew bin).
for d in /opt/homebrew/bin /usr/local/bin /opt/homebrew/opt/postgresql@17/bin /usr/local/opt/postgresql@17/bin; do
  [ -d "$d" ] && case ":$PATH:" in *":$d:"*) ;; *) PATH="$d:$PATH" ;; esac
done
export PATH

have() { command -v "$1" >/dev/null 2>&1; }
python_ok() {
  for c in python3.13 python3.12 python3; do
    have "$c" && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' 2>/dev/null && return 0
  done
  return 1
}
node_ok() { have node && [ "$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0)" -ge 20 ]; }
docker_ok() { have docker && docker info >/dev/null 2>&1; }
pg_port() { p="$(grep '^POSTGRES_PORT=' .env 2>/dev/null | head -1 | cut -d= -f2-)"; echo "${p:-5432}"; }
pg_up() { have pg_isready && pg_isready -q -h localhost -p "$(pg_port)" 2>/dev/null; }
pgvector_ok() { psql -h localhost -p "$(pg_port)" -d postgres -Atc "SELECT 1 FROM pg_available_extensions WHERE name='vector'" 2>/dev/null | grep -q 1; }

say "Nexus"
echo "Checking what this Mac needs..."

# --- 1. Work out what is missing -------------------------------------------
formulae=""
python_ok || formulae="$formulae python@3.12"
node_ok   || formulae="$formulae node"
start_pg=0
if ! docker_ok; then
  if ! have psql; then formulae="$formulae postgresql@17 pgvector"; start_pg=1
  else
    pg_up || start_pg=1
    if pg_up && ! pgvector_ok; then formulae="$formulae pgvector"; fi
  fi
fi

if [ -n "$formulae" ]; then
  have brew || fail "Homebrew is needed to install:$formulae" \
    "Install it from https://brew.sh (one command, takes a few minutes)," \
    "then double-click this file again."
  echo
  echo "These are missing and will be installed with Homebrew:"
  for f in $formulae; do echo "  - $f"; done
  ask "Install them now?" || fail "Nothing was installed." "Install them yourself, then double-click this file again:" "  brew install$formulae"
  # shellcheck disable=SC2086
  brew install $formulae || fail "Homebrew could not install everything." "Scroll up for its error, fix it, then double-click this file again."
fi

if [ "$start_pg" -eq 1 ] && ! pg_up; then
  echo "Starting PostgreSQL..."
  brew services start postgresql@17 >/dev/null 2>&1 || brew services restart postgresql@17 >/dev/null 2>&1
  for _ in $(seq 1 30); do pg_up && break; sleep 1; done
  pg_up || fail "PostgreSQL did not start." "Try:  brew services restart postgresql@17" "then double-click this file again."
fi

# --- 2. A model to answer with (first run only) -----------------------------
# A fresh install is configured for local Ollama models. Without Ollama the
# app still starts; you then pick a provider under Settings → LLM Providers.
if [ ! -f config.yaml ] && ! have ollama; then
  echo
  echo "Nexus needs a language model. The default runs models on this Mac with Ollama"
  echo "(free and private; about 7 GB to download). The alternative is a cloud provider"
  echo "key, which you can enter later under Settings → LLM Providers."
  if ask "Install Ollama and download the local models?"; then
    have brew || fail "Homebrew is needed to install Ollama." "Install it from https://brew.sh, then double-click this file again."
    brew install --cask ollama || echo "Could not install Ollama — continuing without it."
  fi
fi
if have ollama && ! curl -fsS -m 2 http://localhost:11434/api/tags >/dev/null 2>&1; then
  open -ga Ollama 2>/dev/null || (ollama serve >/dev/null 2>&1 &)
  for _ in $(seq 1 20); do curl -fsS -m 2 http://localhost:11434/api/tags >/dev/null 2>&1 && break; sleep 1; done
fi

[ -z "${NEXUS_DRY_RUN:-}" ] || { printf '\n%sDry run: prerequisites are satisfied; stopping before setup.%s\n' "$G" "$N"; exit 0; }

# --- 3. Open the browser once the app answers --------------------------------
port="$(grep '^FRONTEND_PORT=' .env 2>/dev/null | head -1 | cut -d= -f2-)"; port="${port:-3000}"
(
  for _ in $(seq 1 600); do
    if curl -fsS -m 2 -o /dev/null "http://localhost:${port}" 2>/dev/null; then open "http://localhost:${port}"; exit 0; fi
    sleep 1
  done
) &
opener=$!

# --- 4. Install (idempotent) and start ---------------------------------------
say "Setting up and starting Nexus — your browser opens when it is ready."
echo "Keep this window open while you use Nexus. Close it (or press Ctrl+C) to stop."
./setup.sh --local --start --yes
status=$?

kill "$opener" 2>/dev/null
if [ "$status" -ne 0 ] && [ "$status" -ne 130 ]; then
  fail "Nexus did not start (exit $status)." "The messages above say what went wrong." "For a full check run:  ./setup.sh doctor"
fi
