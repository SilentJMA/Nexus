#!/usr/bin/env sh
# Restore a Nexus backup produced by backup.sh.
#
# Usage:  restore.sh <path-to-dump-file>
#
# The dump can be a raw `.dump` (pg_dump custom format) or a `.dump.age`
# (age-encrypted). For an age file the operator must have set
# BACKUP_ENCRYPTION_KEY (age *identity*, i.e. the private key) in the env.
set -eu

: "${POSTGRES_HOST:=postgres}"
: "${POSTGRES_PORT:=5432}"
: "${POSTGRES_DB:=nexus}"
: "${POSTGRES_USER:=ck_user}"
: "${BACKUP_ENCRYPTION_KEY:=}"

if [ $# -lt 1 ]; then
  echo "usage: restore.sh <backup-file>" >&2
  exit 2
fi

input="$1"
if [ ! -f "$input" ]; then
  echo "ERROR: file not found: $input" >&2
  exit 1
fi

log()  { printf '[restore %s] %s\n' "$(date -u +%H:%M:%SZ)" "$1" >&2; }
fail() { log "ERROR: $1"; exit 1; }

# --- Decrypt (if .age) ----------------------------------------------------
case "$input" in
  *.age)
    if [ -z "${BACKUP_ENCRYPTION_KEY}" ]; then
      fail "encrypted backup requires BACKUP_ENCRYPTION_KEY (age identity)"
    fi
    tmpdir="$(mktemp -d)"
    plaintext="${tmpdir}/$(basename "$input" .age)"
    log "decrypting ${input}"
    printf '%s\n' "${BACKUP_ENCRYPTION_KEY}" > "${tmpdir}/identity"
    age --decrypt --identity "${tmpdir}/identity" -o "${plaintext}" "$input" \
      || { rm -rf "${tmpdir}"; fail "age decrypt failed"; }
    rm -f "${tmpdir}/identity"
    input="${plaintext}"
    ;;
esac

# --- Restore --------------------------------------------------------------
log "pg_restore -> ${POSTGRES_DB}@${POSTGRES_HOST}:${POSTGRES_PORT}"
log "WARNING: this drops and recreates every object owned by ${POSTGRES_USER}."

PGPASSWORD="${POSTGRES_PASSWORD:-}" pg_restore \
  --host="${POSTGRES_HOST}" \
  --port="${POSTGRES_PORT}" \
  --username="${POSTGRES_USER}" \
  --dbname="${POSTGRES_DB}" \
  --clean \
  --if-exists \
  --no-owner \
  --no-privileges \
  --jobs=4 \
  "${input}" \
  || fail "pg_restore failed"

log "done."
log "NEXT: this copy predates any erasure made after it was taken."
log "      'make restore' re-applies recorded erasures for you; if you ran this"
log "      script directly, run:  python -m scripts.reapply_erasures  (in the backend)"
