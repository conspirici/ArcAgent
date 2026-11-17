#!/bin/sh
# Postgres backup: pg_dump (custom format, compressed) to /backups, then
# upload to OCI Object Storage through its S3-compatible endpoint.
#
#   backup.sh schedule   loop forever, one backup per day at BACKUP_TIME (UTC)
#   backup.sh once       take one backup now and exit
#   backup.sh restore <file-or-object-key>   restore into $PGDATABASE (DANGER)
#
# Environment (from .env):
#   PGHOST PGUSER PGPASSWORD PGDATABASE        set by compose.prod.yml
#   BACKUP_TIME=02:30                          daily run time, UTC (HH:MM)
#   BACKUP_KEEP_LOCAL_DAYS=7                   local retention
#   OCI_S3_ENDPOINT=https://<namespace>.compat.objectstorage.<region>.oraclecloud.com
#   OCI_S3_REGION=<region, e.g. eu-frankfurt-1>
#   OCI_BACKUP_BUCKET=arcagent-backups
#   AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY  an OCI "Customer Secret Key"
# Remote retention is an Object Storage lifecycle rule (docs/DEPLOYMENT.md).
# Without OCI_* set, backups stay local only (and a warning is logged).
set -eu

BACKUP_DIR=/backups
BACKUP_TIME="${BACKUP_TIME:-02:30}"
KEEP_DAYS="${BACKUP_KEEP_LOCAL_DAYS:-7}"

log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) backup: $*"; }

remote_enabled() {
  [ -n "${OCI_S3_ENDPOINT:-}" ] && [ -n "${OCI_BACKUP_BUCKET:-}" ] && [ -n "${AWS_ACCESS_KEY_ID:-}" ]
}

s3() {
  AWS_DEFAULT_REGION="${OCI_S3_REGION:-us-ashburn-1}" \
    aws --endpoint-url "$OCI_S3_ENDPOINT" s3 "$@"
}

take_backup() {
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  file="$BACKUP_DIR/${PGDATABASE}-${stamp}.dump"
  mkdir -p "$BACKUP_DIR"
  log "dumping $PGDATABASE to $file"
  pg_dump --format=custom --compress=9 --no-owner --file="$file.partial"
  mv "$file.partial" "$file"
  # Sanity check: the archive's table of contents must be readable.
  pg_restore --list "$file" > /dev/null
  log "dump ok ($(du -h "$file" | cut -f1))"

  if remote_enabled; then
    s3 cp --only-show-errors "$file" "s3://$OCI_BACKUP_BUCKET/postgres/$(basename "$file")"
    log "uploaded to s3://$OCI_BACKUP_BUCKET/postgres/$(basename "$file")"
  else
    log "WARNING: OCI_* not configured, backup kept on this host only"
  fi

  find "$BACKUP_DIR" -name '*.dump' -type f -mtime +"$KEEP_DAYS" -print -delete | sed 's/^/pruned /'
}

seconds_until() {
  now=$(date -u +%s)
  target=$(date -u -d "$(date -u +%Y-%m-%d) $1" +%s 2>/dev/null || date -u -D '%Y-%m-%d %H:%M' -d "$(date -u +%Y-%m-%d) $1" +%s)
  [ "$target" -le "$now" ] && target=$((target + 86400))
  echo $((target - now))
}

case "${1:-schedule}" in
  once)
    take_backup
    ;;
  schedule)
    log "scheduled daily at $BACKUP_TIME UTC (local retention ${KEEP_DAYS}d)"
    remote_enabled || log "WARNING: OCI_* not configured, backups will be local only"
    while true; do
      wait_s=$(seconds_until "$BACKUP_TIME")
      log "next backup in ${wait_s}s"
      sleep "$wait_s"
      take_backup || log "ERROR: backup failed (will retry tomorrow)"
    done
    ;;
  restore)
    src="${2:?usage: backup.sh restore <local file | object key under postgres/>}"
    if [ ! -f "$src" ]; then
      remote_enabled || { log "no such local file and OCI not configured"; exit 1; }
      s3 cp "s3://$OCI_BACKUP_BUCKET/postgres/$src" "$BACKUP_DIR/restore.dump"
      src="$BACKUP_DIR/restore.dump"
    fi
    log "restoring $src into $PGDATABASE (existing objects are dropped first)"
    pg_restore --clean --if-exists --no-owner --dbname="$PGDATABASE" "$src"
    log "restore complete"
    ;;
  *)
    echo "usage: backup.sh [schedule|once|restore <file>]" >&2
    exit 2
    ;;
esac
