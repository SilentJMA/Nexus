#!/usr/bin/env sh
# Nightly Nexus backup — pg_dump, optional age encryption, optional rclone push
# to an S3-compatible bucket, then GFS-rotation prune.
#
# Env inputs:
#   POSTGRES_HOST / POSTGRES_PORT / POSTGRES_DB / POSTGRES_USER / POSTGRES_PASSWORD
#   BACKUP_DIR                        target dir inside the container (bound to a
#                                     named volume; default /backups)
#   BACKUP_RETENTION_DAILY            default 7
#   BACKUP_RETENTION_WEEKLY           default 4
#   BACKUP_RETENTION_MONTHLY          default 6
#   BACKUP_ENCRYPTION_KEY             optional; age public key or SSH pubkey.
#                                     Empty -> unencrypted (single-box default).
#   BACKUP_S3_ENDPOINT / _BUCKET      optional; empty -> local only.
#   BACKUP_S3_ACCESS_KEY / _SECRET    creds for rclone S3 remote.
#   BACKUP_S3_PREFIX                  optional path prefix inside the bucket.
set -eu

: "${POSTGRES_HOST:=postgres}"
: "${POSTGRES_PORT:=5432}"
: "${POSTGRES_DB:=nexus}"
: "${POSTGRES_USER:=ck_user}"
: "${BACKUP_DIR:=/backups}"
: "${BACKUP_RETENTION_DAILY:=7}"
: "${BACKUP_RETENTION_WEEKLY:=4}"
: "${BACKUP_RETENTION_MONTHLY:=6}"
: "${BACKUP_ENCRYPTION_KEY:=}"
: "${BACKUP_S3_ENDPOINT:=}"
: "${BACKUP_S3_BUCKET:=}"
: "${BACKUP_S3_ACCESS_KEY:=}"
: "${BACKUP_S3_SECRET:=}"
: "${BACKUP_S3_PREFIX:=nexus}"

mkdir -p "${BACKUP_DIR}"

stamp="$(date -u +%Y-%m-%dT%H-%M-%SZ)"
raw="${BACKUP_DIR}/nexus-${stamp}.dump"
outfile="${raw}"

log()  { printf '[backup %s] %s\n' "$(date -u +%H:%M:%SZ)" "$1" >&2; }
fail() { log "ERROR: $1"; exit 1; }

# --- Dump -----------------------------------------------------------------
log "pg_dump ${POSTGRES_DB}@${POSTGRES_HOST}:${POSTGRES_PORT} -> ${raw}"
PGPASSWORD="${POSTGRES_PASSWORD:-}" pg_dump \
  --host="${POSTGRES_HOST}" \
  --port="${POSTGRES_PORT}" \
  --username="${POSTGRES_USER}" \
  --dbname="${POSTGRES_DB}" \
  --format=custom \
  --compress=6 \
  --no-owner \
  --no-privileges \
  --file="${raw}" \
  || fail "pg_dump failed"

log "wrote $(wc -c < "${raw}") bytes"

# --- Manifest -------------------------------------------------------------
# Row counts at backup time. A restore drill compares a restored copy against
# these, so a dump that restores but is missing data is caught. Numbers only.
manifest="${BACKUP_DIR}/nexus-${stamp}.manifest.json"
count() {
  PGPASSWORD="${POSTGRES_PASSWORD:-}" psql \
    --host="${POSTGRES_HOST}" --port="${POSTGRES_PORT}" \
    --username="${POSTGRES_USER}" --dbname="${POSTGRES_DB}" \
    --tuples-only --no-align --command="SELECT count(*) FROM $1" 2>/dev/null || true
}
{
  printf '{"backup": "%s", "taken_at": "%s", "rows": {' "$(basename "${raw}")" "${stamp}"
  sep=""
  for table in users conversations api_keys data_sources projects \
               slack_embeddings code_embeddings wiki_embeddings custom_embeddings; do
    n="$(count "${table}")"
    case "${n}" in
      ''|*[!0-9]*) continue ;;
    esac
    printf '%s"%s": %s' "${sep}" "${table}" "${n}"
    sep=", "
  done
  printf '}}\n'
} > "${manifest}"
log "wrote manifest ${manifest}"

# --- Encrypt (optional) ---------------------------------------------------
if [ -n "${BACKUP_ENCRYPTION_KEY}" ]; then
  encrypted="${raw}.age"
  log "encrypting with age -> ${encrypted}"
  echo "${BACKUP_ENCRYPTION_KEY}" | age --encrypt --recipients-file - -o "${encrypted}" "${raw}" \
    || fail "age encrypt failed"
  rm -f "${raw}"
  outfile="${encrypted}"
fi

# --- Offsite push (optional) ----------------------------------------------
if [ -n "${BACKUP_S3_ENDPOINT}" ] && [ -n "${BACKUP_S3_BUCKET}" ]; then
  log "rclone push -> ${BACKUP_S3_ENDPOINT}/${BACKUP_S3_BUCKET}/${BACKUP_S3_PREFIX}/"
  rclone \
    --s3-provider=Other \
    --s3-endpoint="${BACKUP_S3_ENDPOINT}" \
    --s3-access-key-id="${BACKUP_S3_ACCESS_KEY}" \
    --s3-secret-access-key="${BACKUP_S3_SECRET}" \
    copyto "${outfile}" ":s3:${BACKUP_S3_BUCKET}/${BACKUP_S3_PREFIX}/$(basename "${outfile}")" \
    || log "WARN: rclone push failed (local backup retained)"
fi

# --- GFS-rotation prune ---------------------------------------------------
# Names sort chronologically thanks to the ISO timestamp; each backup starts
# with the day it was taken so we can bucket by day / week / month cheaply.
prune_local() {
  keep_daily=$1
  keep_weekly=$2
  keep_monthly=$3

  cd "${BACKUP_DIR}" || return 0

  # Newest -> oldest
  ls -1 nexus-*.dump* 2>/dev/null | sort -r > /tmp/all
  seen_daily_days=""
  seen_weekly_weeks=""
  seen_monthly_months=""
  daily=0; weekly=0; monthly=0

  # Keep decisions written to /tmp/keep as we walk newest -> oldest.
  : > /tmp/keep

  while IFS= read -r f; do
    day=$(printf '%s' "$f" | sed -n 's/^nexus-\([0-9-]*\)T.*/\1/p')
    [ -z "$day" ] && continue

    # daily
    if [ "$daily" -lt "$keep_daily" ] && ! echo "$seen_daily_days" | grep -q "$day"; then
      seen_daily_days="$seen_daily_days $day"
      daily=$((daily + 1))
      echo "$f" >> /tmp/keep
      continue
    fi

    # weekly (bucket by ISO week)
    week=$(date -d "$day" +%G-W%V 2>/dev/null || echo "$day")
    if [ "$weekly" -lt "$keep_weekly" ] && ! echo "$seen_weekly_weeks" | grep -q "$week"; then
      seen_weekly_weeks="$seen_weekly_weeks $week"
      weekly=$((weekly + 1))
      echo "$f" >> /tmp/keep
      continue
    fi

    # monthly
    month=$(printf '%s' "$day" | cut -c1-7)
    if [ "$monthly" -lt "$keep_monthly" ] && ! echo "$seen_monthly_months" | grep -q "$month"; then
      seen_monthly_months="$seen_monthly_months $month"
      monthly=$((monthly + 1))
      echo "$f" >> /tmp/keep
      continue
    fi
  done < /tmp/all

  # Delete anything in /tmp/all that isn't in /tmp/keep.
  while IFS= read -r f; do
    grep -qxF "$f" /tmp/keep || {
      log "pruning ${f}"
      rm -f "$f" "${f%%.dump*}.manifest.json"
    }
  done < /tmp/all

  rm -f /tmp/all /tmp/keep
}

prune_local "${BACKUP_RETENTION_DAILY}" "${BACKUP_RETENTION_WEEKLY}" "${BACKUP_RETENTION_MONTHLY}"

log "done: ${outfile}"
