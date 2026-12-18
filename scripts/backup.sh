#!/usr/bin/env bash
# Backs up the database with pg_dump, checks that pg_restore can read the file, and
# uploads it to S3 when BACKUP_BUCKET is set. The server runs it every night.
#
#   scripts/backup.sh [label]       label: nightly, pre-deploy, manual (the default)...
#
# Settings, from the environment:
#   BACKUP_DIR            where the file goes (default /var/backups/ohq)
#   BACKUP_BUCKET         S3 bucket to upload to, under backups/ (default: no upload)
#   COMPOSE_PROJECT_NAME  default office-hours-queue
#   METRICS_DIR           node_exporter's textfile folder, for the "backup missed"
#                         alert (default /var/lib/node_exporter/textfile; skipped if absent)
set -euo pipefail

label="${1:-manual}"
[[ "$label" =~ ^[a-z0-9-]+$ ]] || { echo "The label may use only a-z, 0-9 and -." >&2; exit 2; }
project="${COMPOSE_PROJECT_NAME:-office-hours-queue}"
dir="${BACKUP_DIR:-/var/backups/ohq}"
bucket="${BACKUP_BUCKET:-}"
metrics="${METRICS_DIR:-/var/lib/node_exporter/textfile}"
keep_on_disk=3

db=$(docker ps --quiet --filter "label=com.docker.compose.project=$project" \
  --filter "label=com.docker.compose.service=db")
[ -n "$db" ] || { echo "The $project database container isn't running." >&2; exit 1; }

umask 077
mkdir -p "$dir"
name="office_hours-$(date -u +%Y%m%dT%H%M%SZ)-$label.dump"
file="$dir/$name"
trap 'rm -f "$file.partial"' EXIT

# Custom format: compressed, and pg_restore can restore all of it or any part.
docker exec "$db" sh -c 'pg_dump --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --format=custom' \
  > "$file.partial"
# A file pg_restore can't read isn't a backup.
docker exec -i "$db" pg_restore --list < "$file.partial" > /dev/null
mv "$file.partial" "$file"
size=$(wc -c < "$file" | tr -d ' ')
echo "Backed up to $file ($size bytes)."

if [ -n "$bucket" ]; then
  aws s3 cp --only-show-errors "$file" "s3://$bucket/backups/$name"
  echo "Uploaded to s3://$bucket/backups/$name."
fi

if [ -d "$metrics" ]; then
  cat > "$metrics/ohq_backup.prom.tmp" <<METRICS
# HELP ohq_backup_last_success_timestamp_seconds When the last database backup finished.
# TYPE ohq_backup_last_success_timestamp_seconds gauge
ohq_backup_last_success_timestamp_seconds $(date +%s)
# HELP ohq_backup_size_bytes Size of the last database backup.
# TYPE ohq_backup_size_bytes gauge
ohq_backup_size_bytes $size
METRICS
  chmod 644 "$metrics/ohq_backup.prom.tmp"
  mv "$metrics/ohq_backup.prom.tmp" "$metrics/ohq_backup.prom"
fi

# The server's disk keeps the newest few; S3 keeps the rest.
find "$dir" -maxdepth 1 -name 'office_hours-*.dump' -type f | sort -r \
  | tail -n +$((keep_on_disk + 1)) | xargs -r rm -f --
