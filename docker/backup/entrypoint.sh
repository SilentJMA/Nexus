#!/usr/bin/env sh
# Entry-point dispatch — either start crond, run one backup, or run a restore.
#
#   cron               (default) install crontab from BACKUP_SCHEDULE and tail
#                      the backup log
#   backup             run one backup and exit
#   restore <file>     run a restore of <file> (relative to /backups) and exit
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
    echo "usage: $0 {cron|backup|restore <file>}" >&2
    exit 2
    ;;
esac
