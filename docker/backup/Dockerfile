# Minimal Alpine image for the Nexus backup cron.
# - postgresql17-client for pg_dump / pg_restore matching the pgvector/pg17 image
# - age for optional at-rest encryption
# - rclone for optional S3-compatible offsite push
# - dcron as the scheduler
FROM alpine:3.25@sha256:69447917796609cfd4bc55d0e4989e311549510ca3c5ee4eb768e25dce5f78bc

RUN apk add --no-cache \
      postgresql17-client \
      age \
      rclone \
      dcron \
      tzdata \
      ca-certificates \
      bash

COPY backup.sh   /usr/local/bin/nexus-backup
COPY restore.sh  /usr/local/bin/nexus-restore
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /usr/local/bin/nexus-backup /usr/local/bin/nexus-restore /entrypoint.sh

# BACKUP_DIR is mounted from a named volume; crond writes here too.
ENV BACKUP_DIR=/backups
VOLUME ["/backups"]

ENTRYPOINT ["/entrypoint.sh"]
CMD ["cron"]
