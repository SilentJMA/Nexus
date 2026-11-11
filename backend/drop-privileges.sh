#!/bin/sh
# Image entry point: make sure the application does not run as root, then run
# the command (the API server by default; `docker compose run backend ...`
# goes through here too).
#
# Started as root, it hands the writable locations to an unprivileged user and
# re-executes the command as that user. Started as anyone else (for example
# with `user:` in a compose file), it changes nothing and just runs the command.
#
# Which user:
#   NEXUS_UID / NEXUS_GID   when set
#   the owner of the mounted /app/config.yaml, when that is not root - so that
#                           settings saved in the web interface can still be
#                           written to the file, and its ownership on the host
#                           does not change
#   10001 (nexus)           otherwise
set -e

if [ "$(id -u)" != "0" ]; then
  exec "$@"
fi

uid="${NEXUS_UID:-}"
gid="${NEXUS_GID:-}"
if [ -z "$uid" ] && [ -f /app/config.yaml ]; then
  owner="$(stat -c %u /app/config.yaml 2>/dev/null || echo 0)"
  if [ "$owner" != "0" ]; then
    uid="$owner"
    gid="$(stat -c %g /app/config.yaml 2>/dev/null || echo "$owner")"
  fi
fi
uid="${uid:-10001}"
gid="${gid:-$uid}"

if [ "$uid" = "0" ]; then
  echo "[drop-privileges] NEXUS_UID=0 was asked for: running as root." >&2
  exec "$@"
fi

if ! command -v setpriv >/dev/null 2>&1; then
  echo "[drop-privileges] WARNING: setpriv is missing from this image; running as root." >&2
  exec "$@"
fi

# Volumes and the working directory: uploads, the erasure ledger kept next to
# the backups, model caches under HOME, and files the app creates beside its
# code (an audit file sink, for instance). The code itself stays root-owned.
chown "$uid:$gid" /app 2>/dev/null || true
for dir in /app/uploads /backups "${HOME:-/home/nexus}"; do
  if [ -d "$dir" ]; then
    chown -R "$uid:$gid" "$dir" 2>/dev/null \
      || echo "[drop-privileges] WARNING: could not take ownership of $dir; writes there may fail." >&2
  fi
done
# A root-owned config.yaml would be read-only for the application.
if [ -f /app/config.yaml ] && [ "$(stat -c %u /app/config.yaml 2>/dev/null || echo 0)" = "0" ]; then
  chown "$uid:$gid" /app/config.yaml 2>/dev/null || true
fi

exec setpriv --reuid="$uid" --regid="$gid" --clear-groups "$@"
