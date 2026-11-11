#!/usr/bin/env sh
# Entry-point dispatch — either start crond, run one backup, or run a restore.
#
#   cron               (default) install crontab from BACKUP_SCHEDULE and tail
#                      the backup log
#   backup             run one backup and exit
#   restore <file>     run a restore of <file> (relative to /backups) and exit
#   drill-restore      restore the newest dump into a scratch database
#   drill-drop         drop that scratch database
set -eu

: "${BACKUP_SCHEDULE:=0 3 * * *}"   # 03:00 UTC daily by default

cmd="${1:-cron}"
shift || true

case "$cmd" in
  backup)
    exec /usr/local/bin/nexus-backup "$@"
    ;;
  restore)
    if [ $# -lt 1 ]; then
      echo "usage: restore <file>" >&2
      exit 2
    fi
    # If the caller passed a bare filename, look in /backups.
    file="$1"
    if [ ! -f "$file" ] && [ -f "/backups/$file" ]; then
      file="/backups/$file"
    fi
    exec /usr/local/bin/nexus-restore "$file"
    ;;
  drill-restore)
    # Restore the newest dump into a scratch database (created here, dropped
    # by drill-drop). Prints the dump's file name on stdout.
    : "${DRILL_DB:=nexus_restore_drill}"
    newest="$(ls -1 /backups/nexus-*.dump* 2>/dev/null | sort -r | head -n 1)"
    if [ -z "${newest}" ]; then
      echo "no backup found in /backups - run a backup first" >&2
      exit 1
    fi
    export PGPASSWORD="${POSTGRES_PASSWORD:-}"
    psql --host="${POSTGRES_HOST:-postgres}" --port="${POSTGRES_PORT:-5432}" \
      --username="${POSTGRES_USER:-ck_user}" --dbname="${POSTGRES_DB:-nexus}" \
      --command="DROP DATABASE IF EXISTS ${DRILL_DB}" \
      --command="CREATE DATABASE ${DRILL_DB}" >&2
    POSTGRES_DB="${DRILL_DB}" /usr/local/bin/nexus-restore "${newest}" >&2
    basename "${newest}"
    ;;
  drill-drop)
    : "${DRILL_DB:=nexus_restore_drill}"
    PGPASSWORD="${POSTGRES_PASSWORD:-}" psql --host="${POSTGRES_HOST:-postgres}" \
      --port="${POSTGRES_PORT:-5432}" --username="${POSTGRES_USER:-ck_user}" \
      --dbname="${POSTGRES_DB:-nexus}" --command="DROP DATABASE IF EXISTS ${DRILL_DB}"
    ;;
  cron)
    # Materialise a crontab that runs `nexus-backup` on the configured schedule.
    # Export the current env into the crontab so pg_dump / rclone see the same
    # values the entrypoint had.
    crontab_file=/etc/crontabs/root
    : > "${crontab_file}"
    env | grep -E '^(POSTGRES_|BACKUP_)' | sed 's/^/export /' > /tmp/env
    echo "${BACKUP_SCHEDULE} . /tmp/env; /usr/local/bin/nexus-backup >> /backups/backup.log 2>&1" >> "${crontab_file}"
    echo "[entrypoint] crontab installed: ${BACKUP_SCHEDULE}"
    touch /backups/backup.log
    exec crond -f -l 8
    ;;
  *)
    echo "usage: $0 {cron|backup|restore <file>|drill-restore|drill-drop}" >&2
    exit 2
    ;;
esac
